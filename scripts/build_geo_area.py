#!/usr/bin/env python3
"""
data/osm/<駅名>_*.json（fetch_osm_area.py で取得）から、内陸の駅（海のない街）の地図の背景（Dart）を作る。
データ: © OpenStreetMap contributors（ODbL）。Googleのデータは使わない。
使い方: python3 build_geo_area.py demachiyanagi
出力:   geo/<駅名>_geo.dart
"""
import json, math, os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HERE = os.path.join(ROOT, "data", "osm")
APP = os.path.join(ROOT, "geo")
AREAS = {
    # 名前: (原点の緯度, 原点の経度, 残す範囲(南,西,北,東), Dartの定数名)
    "demachiyanagi": (35.0306702, 135.7731889, (35.008, 135.748, 35.052, 135.798), "kDemachiyanagiGeo"),
    "kitahama": (34.6915050, 135.5065821, (34.673, 135.485, 34.707, 135.528), "kKitahamaGeo"),
    "matsumoto": (36.2307482, 137.9641918, (36.218, 137.953, 36.254, 137.992), "kMatsumotoGeo"),
    "ohorikoen": (33.590105, 130.378760, (33.568, 130.357, 33.605, 130.403), "kOhorikoenGeo"),
    "sendagi": (35.725545, 139.763281, (35.701, 139.734, 35.750, 139.792), "kSendagiGeo"),
    "kichijoji": (35.7031389, 139.5802187, (35.679, 139.541, 35.724, 139.617), "kKichijojiGeo"),
    "naha": (26.2171925, 127.6925906, (26.190, 127.660, 26.245, 127.725), "kNahaGeo"),
}



# 海と池の中の島を描く駅。水の面の向きをそろえ、島は逆向きにして「穴」にする（描く側は直さずに済む）
SEA_AND_ISLANDS = {"ohorikoen", "naha"}
# 開いた海岸線を閉じる外周。海が北にある駅は既定、那覇は海が西（海岸線は北→南西へ）
SEA_CLOSE = {"naha": lambda c: c + [(c[-1][0], 127.63), (26.27, 127.63), (26.27, c[0][1])]}


def stitch(ways):
    """向きを変えずに、端がつながる線をつないでいく（海岸線は向きに意味がある）。"""
    ways, chains = list(ways), []
    while ways:
        c = ways.pop(0)
        grew = True
        while grew and c[0] != c[-1]:
            grew = False
            for i, s in enumerate(ways):
                if s[0] == c[-1]:
                    c = c + s[1:]
                elif s[-1] == c[0]:
                    c = s[:-1] + c
                else:
                    continue
                ways.pop(i)
                grew = True
                break
        chains.append(c)
    return chains


def oriented(pts, positive):
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
    return pts if (area > 0) == positive else pts[::-1]


def expand_relations(elements):
    """multipolygon の外周（outer）をつなぎ合わせ、閉じた形の way として追加する（内側の穴は無視）。"""
    out = []
    for e in elements:
        if e["type"] != "relation":
            out.append(e)
            continue
        segs = [[(p["lat"], p["lon"]) for p in m["geometry"]]
                for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
        while segs:
            ring = segs.pop(0)
            grew = True
            while grew and ring[0] != ring[-1]:
                grew = False
                for i, sg in enumerate(segs):
                    if sg[0] == ring[-1]:
                        ring += sg[1:]
                    elif sg[-1] == ring[-1]:
                        ring += sg[::-1][1:]
                    elif sg[-1] == ring[0]:
                        ring = sg[:-1] + ring
                    elif sg[0] == ring[0]:
                        ring = sg[::-1][:-1] + ring
                    else:
                        continue
                    segs.pop(i)
                    grew = True
                    break
            if ring[0] == ring[-1] and len(ring) > 3:
                out.append({"type": "way", "tags": e.get("tags", {}),
                            "geometry": [{"lat": a, "lon": b} for a, b in ring]})
    return out

def make(area):
    lat0, lng0, BOX, CONST = AREAS[area]

    def xy(lat, lng):
        return (0.5 + (lng - lng0) * 111.32 * math.cos(lat0 * math.pi / 180) / 5, 0.5 + (lat0 - lat) * 111.32 / 5)

    def dp(pts, eps):
        if len(pts) < 3:
            return pts
        (x1, y1), (x2, y2) = pts[0], pts[-1]
        dmax, idx = 0, 0
        for i in range(1, len(pts) - 1):
            x0, y0 = pts[i]
            num = abs((y2 - y1) * x0 - (x2 - x1) * y0 + x2 * y1 - y2 * x1)
            den = math.hypot(y2 - y1, x2 - x1) or 1e-12
            d = num / den
            if d > dmax:
                dmax, idx = d, i
        if dmax > eps:
            return dp(pts[: idx + 1], eps)[:-1] + dp(pts[idx:], eps)
        return [pts[0], pts[-1]]

    def inbox(g):
        return any(BOX[0] <= a <= BOX[2] and BOX[1] <= b <= BOX[3] for a, b in g)

    def flat(pts):
        return ",".join(f"{x:.4f},{y:.4f}" for x, y in pts)

    def emit(name, lines):
        s = f"  {name}: [\n"
        for pts in lines:
            s += "    [" + flat(pts) + "],\n"
        return s + "  ],\n"

    main_roads, small_roads, rails, water, water_lines, parks = [], [], [], [], [], []
    road_els = json.load(open(f"{HERE}/{area}_roads.json"))["elements"]
    if os.path.exists(f"{HERE}/{area}_roads2.json"):  # 国道クラスの太い道（取れた駅だけ）
        road_els += json.load(open(f"{HERE}/{area}_roads2.json"))["elements"]
    if os.path.exists(f"{HERE}/{area}_monorail.json"):  # モノレール（取れた駅だけ。線路として描く）
        road_els += json.load(open(f"{HERE}/{area}_monorail.json"))["elements"]
    for e in road_els:
        if e["type"] != "way" or "geometry" not in e:
            continue
        g = [(p["lat"], p["lon"]) for p in e["geometry"]]
        if not inbox(g):
            continue
        t = e.get("tags", {})
        pts = dp([xy(a, b) for a, b in g], 0.0008)
        if t.get("railway"):
            rails.append(pts)
        elif t.get("highway") in ("primary", "secondary", "tertiary", "motorway", "trunk", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"):
            main_roads.append(pts)
        elif t.get("highway") in ("footway", "path", "service"):
            continue  # 細すぎる道は省く（容量のため）
        else:
            small_roads.append(pts)
    for e in expand_relations(json.load(open(f"{HERE}/{area}_water.json"))["elements"]):
        if e["type"] != "way" or "geometry" not in e:
            continue
        g = [(p["lat"], p["lon"]) for p in e["geometry"]]
        if not inbox(g):
            continue
        t = e.get("tags", {})
        closed = g[0] == g[-1] and len(g) > 3
        if closed and (t.get("natural") == "water" or t.get("waterway") == "riverbank"):
            pts = dp([xy(a, b) for a, b in g[:-1]], 0.0006)  # 閉じた形は、最後の点（始点と同じ）を除いて簡略化する
            if len(pts) >= 3:
                water.append(pts)
        elif t.get("waterway") in ("river", "canal", "stream"):
            water_lines.append(dp([xy(a, b) for a, b in g], 0.0006))
    if area in SEA_AND_ISLANDS:
        water = [oriented(p, True) for p in water]
        holes = []
        for e in json.load(open(f"{HERE}/{area}_water.json"))["elements"]:
            if e["type"] != "relation":
                continue
            inner = [[(p["lat"], p["lon"]) for p in m["geometry"]]
                     for m in e.get("members", []) if m.get("role") == "inner" and m.get("geometry")]
            holes += [c for c in stitch(inner) if c[0] == c[-1] and len(c) > 3]
        coast = [[(p["lat"], p["lon"]) for p in e["geometry"]]
                 for e in json.load(open(f"{HERE}/{area}_coast.json"))["elements"]]
        for c in stitch(coast):
            if c[0] == c[-1]:
                holes.append(c)  # 海の中の島
                continue
            if area in SEA_CLOSE:
                ring = SEA_CLOSE[area](c)
            else:
                # 開いた海岸線は東から西へ向かう（右手＝北が海）。地図の外の北側を回って閉じる
                assert c[0][1] > c[-1][1], "海が北にある場合だけに対応"
                ring = c + [(c[-1][0], 130.30), (33.70, 130.30), (33.70, 130.46), (c[0][0], 130.46)]
            water.append(oriented(dp([xy(a, b) for a, b in ring], 0.0006), True))
        for c in holes:
            pts = dp([xy(a, b) for a, b in c[:-1]], 0.0006)
            if len(pts) >= 3:
                water.append(oriented(pts, False))
    green_els = json.load(open(f"{HERE}/{area}_green.json"))["elements"]
    if os.path.exists(f"{HERE}/{area}_green2.json"):  # 複数の線をまとめた形の公園・森（取れた駅だけ）
        green_els += json.load(open(f"{HERE}/{area}_green2.json"))["elements"]
    if os.path.exists(f"{HERE}/{area}_cemetery.json"):  # 緑に塗る霊園・墓地（指定した駅だけ）
        green_els += json.load(open(f"{HERE}/{area}_cemetery.json"))["elements"]
    for e in expand_relations(green_els):
        if e["type"] != "way" or "geometry" not in e:
            continue
        g = [(p["lat"], p["lon"]) for p in e["geometry"]]
        if not inbox(g) or g[0] != g[-1] or len(g) < 4:
            continue
        pts = dp([xy(a, b) for a, b in g[:-1]], 0.001)
        if len(pts) < 3:
            continue
        # 小さすぎる緑地は省く
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        if (max(xs) - min(xs)) * (max(ys) - min(ys)) < 0.00002:
            continue
        parks.append(pts)
    # 手で囲んだ緑地（OSMにない公園まわりの緑。OSMのデータとは別ファイルに分けて持つ）
    if os.path.exists(f"{HERE}/{area}_green_hand.json"):
        for poly in json.load(open(f"{HERE}/{area}_green_hand.json"))["polygons"]:
            parks.append(dp([xy(a, b) for a, b in poly], 0.001))

    out = f"// 自動生成（scripts/build_geo_area.py）。手で直さない。\n"
    out += "// 地図データ: © OpenStreetMap contributors（Open Database License 1.0）。https://www.openstreetmap.org/copyright\n"
    if os.path.exists(f"{HERE}/{area}_green_hand.json"):
        out += "// 緑地の一部は、OSMにない範囲を、国土地理院の地図を見て目で追って足したもの（OSMのデータではない）。\n"
    out += "// 座標は、yoridou_data.dart の mapPosOf と同じ投影（原点は駅）。\n"
    out += "import 'area_geo.dart';\n\n"
    out += f"const AreaGeo {CONST} = AreaGeo(\n  sea: false,\n"
    out += emit("water", water) + emit("waterLines", water_lines) + emit("parks", parks)
    out += emit("mainRoads", main_roads) + emit("smallRoads", small_roads) + emit("rails", rails)
    out += ");\n"
    path = f"{APP}/{area}_geo.dart"
    open(path, "w", encoding="utf-8").write(out)
    print(len(water), len(water_lines), len(parks), len(main_roads), len(small_roads), len(rails), len(out) // 1024, "KB ->", path)


if __name__ == "__main__":
    make(sys.argv[1])
