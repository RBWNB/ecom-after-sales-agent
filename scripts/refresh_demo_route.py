"""更新演示订单的高德道路折线和配套底图；仅发送固定公开坐标，输出不含凭据。"""
import argparse
import json
import math
from pathlib import Path
import sys
from urllib.parse import urlencode

import httpx

ROOT = Path(__file__).resolve().parents[1]
ROUTES = {
    "hangzhou": ("杭州", "城东演示仓", "湖滨演示收货点", "120.212,30.291", "120.164,30.250"),
    "shanghai": ("上海", "徐汇演示仓", "陆家嘴演示收货点", "121.437,31.188", "121.505,31.240"),
    "nanjing": ("南京", "玄武演示仓", "秦淮演示收货点", "118.797,32.071", "118.788,32.020"),
    "suzhou": ("苏州", "姑苏演示仓", "园区演示收货点", "120.610,31.319", "120.701,31.316"),
}
ASSETS = ROOT / "web/src/customer/demo-routes"
WORLD = 256 * 2 ** 13


def projected(lon, lat):
    """将 GCJ-02 经纬度映射到固定级别的墨卡托平面，保持与静态底图一致。"""
    return lon / 360 * WORLD, -math.asinh(math.tan(math.radians(lat))) / (2 * math.pi) * WORLD


def generate(client, key, spec):
    city, origin_label, destination_label, origin, destination = spec
    response = client.get("https://restapi.amap.com/v5/direction/driving", params={
        "key": key, "origin": origin, "destination": destination, "show_fields": "polyline"})
    response.raise_for_status()
    data = response.json()
    if data.get("status") != "1":
        raise ValueError("route_unavailable")
    path = data["route"]["paths"][0]
    coordinates = [projected(*map(float, pt.split(","))) for step in path["steps"]
                   for pt in step["polyline"].split(";")]
    xs, ys = zip(*coordinates)
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    zoom = min(16, 13 + math.floor(math.log2(min(320 / (max(xs) - min(xs)),
                                                266 / (max(ys) - min(ys))))))
    lon = cx * 360 / WORLD
    lat = math.degrees(math.atan(math.sinh(-cy * 2 * math.pi / WORLD)))
    points = []
    for x, y in coordinates:
        point = [round((x - cx) * 2 ** (zoom - 13) + 205, 2),
                 round((y - cy) * 2 ** (zoom - 13) + 178, 2)]
        if not points or math.dist(point, points[-1]) > 0.5:
            points.append(point)
    if len(points) < 2:
        raise ValueError("empty_route")
    image = client.get("https://restapi.amap.com/v3/staticmap", params={
        "key": key, "location": f"{lon:.8f},{lat:.8f}", "zoom": zoom, "size": "410*356", "scale": 2})
    image.raise_for_status()
    if not image.headers.get("content-type", "").startswith("image/"):
        raise ValueError("basemap_unavailable")
    metadata = {
        "city": city, "originLabel": origin_label, "destinationLabel": destination_label,
        "longitude": lon, "latitude": lat, "zoom": zoom, "track": points,
        "distanceMeters": int(path["distance"]),
        "roads": list(dict.fromkeys(step["road"] for step in path["steps"] if step.get("road"))),
        "mapUrl": "https://uri.amap.com/navigation?" + urlencode({
            "from": origin + "," + origin_label, "to": destination + "," + destination_label, "mode": "car"}),
    }
    return metadata, image.content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", choices=ROUTES, action="append", help="不传则更新四条路线")
    args = parser.parse_args()
    key = next(line.split("=", 1)[1].strip().strip('"\'') for line in
               (ROOT / "agent/.env").read_text().splitlines() if line.startswith("MAP_API_KEY="))
    # 全部响应核对通过后再写入，失败时保持既有路线文件。
    results = {}
    with httpx.Client(timeout=20, trust_env=False) as client:
        for name in args.route or ROUTES:
            results[name] = generate(client, key, ROUTES[name])
    ASSETS.mkdir(exist_ok=True)
    for name, (metadata, image) in results.items():
        (ASSETS / (name + ".json")).write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
        (ASSETS / (name + ".png")).write_bytes(image)
        print(f"{metadata['city']} · {metadata['distanceMeters']} 米 · {len(metadata['track'])} 个轨迹点")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"更新未完成（{type(exc).__name__}），请检查地图服务配置。")
