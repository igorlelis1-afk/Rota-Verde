#!/usr/bin/env python3
"""
Converte os semáforos e radares extraídos do OpenStreetMap (recorte da Geofabrik)
em arquivos por região de 0,1° (~11 km) que o Rota Verde lê direto do GitHub Pages.

Uso:  python tools/osm_semaforos.py sinais.geojsonseq sudeste.poly

Entrada: saída do "osmium export -f geojsonseq" (um ponto por linha) e o .poly da região.
Saída:
  osm/t/<i>_<j>.json  {"n": [[lat, lon], ...], "c": [[lat, lon, limite], ...]}
  osm/index.json      data, contagens, regiões com dados e a cobertura da região
A cobertura lista as regiões totalmente dentro do recorte: nelas o app confia no arquivo
(se não houver arquivo, não há semáforo) e não consulta os servidores do OpenStreetMap.
"""
import json, math, os, sys
from datetime import datetime, timezone

SAIDA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "osm")


def ler_poly(caminho):
    aneis, atual, buraco = [], None, False
    linhas = [l.strip() for l in open(caminho, encoding="utf-8") if l.strip()]
    for t in linhas[1:]:  # a primeira linha é o nome da região
        if t == "END":
            if atual is not None:
                if not buraco and len(atual) >= 3:
                    aneis.append(atual)
                atual = None
            continue
        partes = t.split()
        if len(partes) == 1:  # cabeçalho de um novo anel
            atual, buraco = [], partes[0].startswith("!")  # "!" marca buraco
            continue
        if atual is None:
            continue
        atual.append((float(partes[0]), float(partes[1])))  # (lon, lat)
    if not aneis:
        raise SystemExit("arquivo .poly sem polígono")
    return aneis


def dentro(lon, lat, aneis):
    for anel in aneis:
        c = False
        j = len(anel) - 1
        for i in range(len(anel)):
            xi, yi = anel[i]
            xj, yj = anel[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                c = not c
            j = i
        if c:
            return True
    return False


def cobertura(aneis):
    """Regiões de 0,1° com os quatro cantos dentro do recorte, em faixas por linha."""
    lons = [p[0] for a in aneis for p in a]
    lats = [p[1] for a in aneis for p in a]
    cob = {}
    for i in range(math.floor(min(lats) * 10), math.ceil(max(lats) * 10)):
        faixa, ini = [], None
        for j in range(math.floor(min(lons) * 10), math.ceil(max(lons) * 10) + 1):
            ok = all(dentro((j + dx) / 10, (i + dy) / 10, aneis) for dx in (0, 1) for dy in (0, 1))
            if ok and ini is None:
                ini = j
            if not ok and ini is not None:
                faixa.append([ini, j - 1])
                ini = None
        if ini is not None:
            faixa.append([ini, j])
        if faixa:
            cob[str(i)] = faixa
    return cob


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    aneis = ler_poly(sys.argv[2])
    regioes, nsig, ncam = {}, 0, 0
    for linha in open(sys.argv[1], encoding="utf-8"):
        linha = linha.strip().lstrip("\x1e")
        if not linha:
            continue
        try:
            f = json.loads(linha)
            g = f.get("geometry") or {}
            if g.get("type") != "Point":
                continue
            lon, lat = g["coordinates"][:2]
            tags = f.get("properties") or {}
        except (ValueError, KeyError, TypeError):
            continue
        r = regioes.setdefault(f"{math.floor(lat * 10)}_{math.floor(lon * 10)}", {"n": [], "c": []})
        la, lo = round(lat, 6), round(lon, 6)
        if tags.get("highway") == "speed_camera":
            try:
                lim = int(str(tags.get("maxspeed", "0")).split()[0])
            except ValueError:
                lim = 0
            r["c"].append([la, lo, lim])
            ncam += 1
        else:
            r["n"].append([la, lo])
            nsig += 1

    pasta = os.path.join(SAIDA, "t")
    os.makedirs(pasta, exist_ok=True)
    for velho in os.listdir(pasta):
        os.remove(os.path.join(pasta, velho))
    for k, d in regioes.items():
        json.dump(d, open(os.path.join(pasta, k + ".json"), "w"), separators=(",", ":"))
    cob = cobertura(aneis)
    json.dump({
        "gerado": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "regiao": "Sudeste",
        "fonte": "OpenStreetMap via Geofabrik (ODbL)",
        "semaforos": nsig, "radares": ncam,
        "tiles": sorted(regioes), "cobertura": cob,
    }, open(os.path.join(SAIDA, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    total_cob = sum(b - a + 1 for f in cob.values() for a, b in f)
    print(f"{nsig} semáforos e {ncam} radares em {len(regioes)} regiões; cobertura completa em {total_cob} regiões")
    if nsig == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
