#!/usr/bin/env python3
"""
Baixa as bases oficiais de semáforos das prefeituras listadas em semaforos/fontes.json,
converte tudo para latitude/longitude e grava arquivos pequenos por região (0,1° ≈ 11 km)
que o Rota Verde lê direto do GitHub Pages.

Saída:
  semaforos/fontes/<id>.json   pontos de cada fonte (reaproveitados se a fonte falhar)
  semaforos/t/<i>_<j>.json     [[lat, lon, "id_da_fonte"], ...] por região
  semaforos/index.json         lista de regiões, fontes, contagens e data

Tipos de fonte aceitos:
  wfs         serviço WFS (GeoServer) – ex.: GeoSampa
  ckan        portal CKAN com um pacote conhecido (usa o CSV mais recente)
  ckan_busca  portal CKAN, procura um pacote pelo termo
  csv         link direto para um CSV (colunas lat/lon ou geometria)
Só usa a biblioteca padrão do Python.
"""
import csv, io, json, math, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "semaforos")
UA = {"User-Agent": "RotaVerde-semaforos/1.0 (+GitHub Actions)"}
BR = (-34.5, 6.0, -74.5, -28.0)  # lat min, lat max, lon min, lon max


# ----------------------------------------------------------------- utilitários
def baixar(url, tentativas=3, timeout=120):
    erro = None
    for n in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            erro = e
            time.sleep(3 * (n + 1))
    raise RuntimeError(f"falha ao baixar {url}: {erro}")


def texto(b):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def utm_para_latlon(e, n, zona, sul=True):
    """UTM (SIRGAS 2000 / WGS84, elipsoide GRS80) → graus decimais."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, e2 = 0.9996, f * (2 - f)
    ep2 = e2 / (1 - e2)
    x = e - 500000.0
    y = n - 10000000.0 if sul else n
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
          + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
          + (151 * e1**3 / 96) * math.sin(6 * mu) + (1097 * e1**4 / 512) * math.sin(8 * mu))
    s, c, t = math.sin(p1), math.cos(p1), math.tan(p1)
    n1 = a / math.sqrt(1 - e2 * s * s)
    t1, c1 = t * t, ep2 * c * c
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * t / r1) * (d**2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
                                + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d**3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120) / c
    lon0 = math.radians((zona - 1) * 6 - 180 + 3)
    return math.degrees(lat), math.degrees(lon0 + lon)


def no_brasil(lat, lon):
    return BR[0] <= lat <= BR[1] and BR[2] <= lon <= BR[3]


def para_latlon(x, y, zona):
    """Aceita lon/lat, lat/lon (invertido) ou UTM e devolve (lat, lon) ou None."""
    if abs(x) <= 180 and abs(y) <= 90:
        if no_brasil(y, x):
            return y, x
        if no_brasil(x, y):
            return x, y
        return None
    if zona and 100000 < x < 900000 and 6000000 < y < 10500000:
        lat, lon = utm_para_latlon(x, y, zona)
        return (lat, lon) if no_brasil(lat, lon) else None
    return None


NUM = r"-?\d+(?:[.,]\d+)?"


def num(s):
    return float(str(s).strip().replace(",", "."))


# ----------------------------------------------------------------- leitores
def ler_geojson(obj, zona):
    pts = []
    for ft in obj.get("features", []):
        g = ft.get("geometry") or {}
        coords = []
        if g.get("type") == "Point":
            coords = [g["coordinates"]]
        elif g.get("type") == "MultiPoint":
            coords = g["coordinates"]
        for c in coords:
            p = para_latlon(float(c[0]), float(c[1]), zona)
            if p:
                pts.append(p)
    return pts


def ler_csv(raw, zona):
    t = texto(raw)
    amostra = t[:5000]
    try:
        delim = csv.Sniffer().sniff(amostra, delimiters=";,\t|").delimiter
    except csv.Error:
        delim = ";" if amostra.count(";") > amostra.count(",") else ","
    linhas = list(csv.reader(io.StringIO(t), delimiter=delim))
    if len(linhas) < 2:
        return []
    cab = [c.strip().lower() for c in linhas[0]]

    def col(*nomes):
        for i, c in enumerate(cab):
            if c in nomes:
                return i
        return None

    ilat = col("latitude", "lat", "y_lat", "num_latitude")
    ilon = col("longitude", "lon", "long", "lng", "x_lon", "num_longitude")
    igeo = next((i for i, c in enumerate(cab) if c in ("geometria", "geometry", "geom", "the_geom", "wkt", "shape")), None)
    ix, iy = col("x", "coord_x", "utm_x", "este", "easting"), col("y", "coord_y", "utm_y", "norte", "northing")
    pts = []
    for l in linhas[1:]:
        try:
            p = None
            if ilat is not None and ilon is not None and l[ilat].strip() and l[ilon].strip():
                p = para_latlon(num(l[ilon]), num(l[ilat]), zona)
            elif igeo is not None and l[igeo].strip():
                m = re.findall(NUM, l[igeo].replace(", ", " "))
                if len(m) >= 2:
                    p = para_latlon(num(m[0]), num(m[1]), zona)
            elif ix is not None and iy is not None:
                p = para_latlon(num(l[ix]), num(l[iy]), zona)
            if p:
                pts.append(p)
        except (ValueError, IndexError):
            continue
    return pts


# ----------------------------------------------------------------- fontes
def fonte_wfs(f):
    base = f["url"]
    params = {"service": "WFS", "version": "1.0.0", "request": "GetFeature",
              "typeName": f["camada"], "outputFormat": "application/json"}
    raw = baixar(base + "?" + urllib.parse.urlencode(params), timeout=300)
    return ler_geojson(json.loads(texto(raw)), f.get("utm_zona"))


def recursos_csv(pacote):
    rs = [r for r in pacote.get("resources", [])
          if (r.get("format") or "").lower() == "csv" or (r.get("url") or "").lower().endswith(".csv")]
    rs.sort(key=lambda r: r.get("created") or r.get("last_modified") or "", reverse=True)
    return rs


def fonte_ckan(f):
    url = f["api"].rstrip("/") + "/api/3/action/package_show?id=" + urllib.parse.quote(f["pacote"])
    pacote = json.loads(texto(baixar(url)))["result"]
    for r in recursos_csv(pacote):
        pts = ler_csv(baixar(r["url"]), f.get("utm_zona"))
        if pts:
            return pts
    raise RuntimeError("nenhum CSV com coordenadas no pacote")


def fonte_ckan_busca(f):
    url = f["api"].rstrip("/") + "/api/3/action/package_search?rows=10&q=" + urllib.parse.quote(f["busca"])
    res = json.loads(texto(baixar(url)))["result"]["results"]
    for pacote in res:
        if "semaf" not in (pacote.get("name", "") + pacote.get("title", "")).lower():
            continue
        for r in recursos_csv(pacote):
            try:
                pts = ler_csv(baixar(r["url"]), f.get("utm_zona"))
            except Exception:  # noqa: BLE001
                continue
            if pts:
                return pts
    raise RuntimeError("nenhum pacote de semáforos com coordenadas encontrado")


def fonte_csv(f):
    return ler_csv(baixar(f["url"]), f.get("utm_zona"))


TIPOS = {"wfs": fonte_wfs, "ckan": fonte_ckan, "ckan_busca": fonte_ckan_busca, "csv": fonte_csv}


# ----------------------------------------------------------------- principal
def main():
    fontes = json.load(open(os.path.join(RAIZ, "fontes.json"), encoding="utf-8"))
    os.makedirs(os.path.join(RAIZ, "fontes"), exist_ok=True)
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resumo, todos = [], []
    for f in fontes:
        arq = os.path.join(RAIZ, "fontes", f["id"] + ".json")
        try:
            pts = TIPOS[f["tipo"]](f)
            if len(pts) < 10:
                raise RuntimeError(f"só {len(pts)} pontos – resposta suspeita")
            pts = sorted({(round(a, 6), round(b, 6)) for a, b in pts})
            json.dump({"nome": f["nome"], "atualizado": agora, "pontos": pts}, open(arq, "w", encoding="utf-8"), ensure_ascii=False)
            print(f"OK   {f['nome']}: {len(pts)} semáforos")
            status = "ok"
        except Exception as e:  # noqa: BLE001
            print(f"ERRO {f['nome']}: {e}", file=sys.stderr)
            status = f"erro: {e}"[:200]
        if os.path.exists(arq):  # usa a última versão boa se a fonte falhou agora
            d = json.load(open(arq, encoding="utf-8"))
            todos += [(a, b, f["id"]) for a, b in d["pontos"]]
            resumo.append({"id": f["id"], "nome": f["nome"], "qtd": len(d["pontos"]), "atualizado": d["atualizado"], "status": status})
        else:
            resumo.append({"id": f["id"], "nome": f["nome"], "qtd": 0, "atualizado": None, "status": status})

    pasta_t = os.path.join(RAIZ, "t")
    os.makedirs(pasta_t, exist_ok=True)
    for velho in os.listdir(pasta_t):
        os.remove(os.path.join(pasta_t, velho))
    regioes = {}
    for lat, lon, fid in todos:
        regioes.setdefault(f"{math.floor(lat * 10)}_{math.floor(lon * 10)}", []).append([lat, lon, fid])
    for k, pts in regioes.items():
        json.dump(pts, open(os.path.join(pasta_t, k + ".json"), "w"), separators=(",", ":"))
    json.dump({"gerado": agora, "fontes": resumo, "tiles": sorted(regioes)},
              open(os.path.join(RAIZ, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(todos)} semáforos em {len(regioes)} regiões")
    if not todos:
        sys.exit(1)


if __name__ == "__main__":
    main()
