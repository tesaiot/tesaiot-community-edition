# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""Draws the hybrid key exchange diagram for the README (English and Thai, light and dark).

    python3 hybrid-key-exchange.py OUTDIR     writes hybrid-key-exchange.<lang>.<theme>.svg
"""
import sys
from html import escape

W, H = 1400, 896
THEMES = {
    "light": dict(bg="#ffffff", ink="#12202f", mute="#52616f", line="#8794a1", box="#f4f6f8", edge="#b9c3cc",
                  host="#fafbfc", pq="#0b7a5c", pqbox="#e3f5ee", new="#b4540a", newbox="#fdf0e3"),
    "dark": dict(bg="#0d1117", ink="#e6edf3", mute="#a5b1bd", line="#7d8894", box="#1a212a", edge="#3d4854",
                 host="#121821", pq="#3fcf9f", pqbox="#10342a", new="#f0a35e", newbox="#38240f"),
}
T = {
    "en": dict(
        title="Hybrid key exchange in TESAIoT Community Edition",
        sub="X25519MLKEM768 on four ports. Traffic recorded from a hybrid connection stays protected against a future quantum computer.",
        host="Docker host",
        rows=[("Browser", "web page, HTTPS API", "443"), ("Device", "HTTPS + client certificate", "9444"),
              ("Device", "MQTT + password", "8884"), ("Web app", "MQTT over WebSocket", "8084"),
              ("Device", "MQTT + client certificate", "8883"), ("Other systems", "API key", "9443")],
        hy="hybrid", cl="classical",
        nginx=("nginx", "ends TLS"), edge=("mqtt-edge", "ends TLS for MQTT"), new="NEW",
        api=("tesa-api, admin-ui", "web and API"), emqx=("EMQX", "MQTT broker"), apisix=("APISIX", "API gateway"),
        inside="inside the Docker network",
        how="How the key is made (TLS 1.3)",
        a=("X25519", "used on the web today"), b=("ML-KEM-768", "NIST standard, FIPS 203"),
        mix=("Both secrets", "go into one session key"), out=("AES-GCM or ChaCha20", "encrypts the data"),
        why="An attacker must break both parts to get the key.",
        notes=["A client without the hybrid exchange connects as before, over TLS 1.2 or 1.3.",
               "Ports 8883 and 9443 do not offer it yet.",
               "Certificates and signatures are still RSA or ECDSA."],
        lg=("hybrid key exchange (if the client offers it)", "classical key exchange")),
    "th": dict(
        title="การแลกกุญแจแบบผสมใน TESAIoT Community Edition",
        sub="X25519MLKEM768 ใน 4 พอร์ต ข้อมูลที่ส่งผ่านการต่อแบบผสม ถึงถูกดักเก็บไว้วันนี้ ก็ยังป้องกันได้ในวันที่มีคอมพิวเตอร์ควอนตัม",
        host="เครื่องที่รัน Docker",
        rows=[("เบราว์เซอร์", "หน้าเว็บ, HTTPS API", "443"), ("อุปกรณ์", "HTTPS + ใบรับรองของอุปกรณ์", "9444"),
              ("อุปกรณ์", "MQTT + รหัสผ่าน", "8884"), ("เว็บแอป", "MQTT ผ่าน WebSocket", "8084"),
              ("อุปกรณ์", "MQTT + ใบรับรองของอุปกรณ์", "8883"), ("ระบบอื่น", "API key", "9443")],
        hy="แบบผสม", cl="แบบเดิม",
        nginx=("nginx", "ปลายทางของ TLS"), edge=("mqtt-edge", "ปลายทาง TLS ของ MQTT"), new="ใหม่",
        api=("tesa-api, admin-ui", "เว็บและ API"), emqx=("EMQX", "MQTT broker"), apisix=("APISIX", "API gateway"),
        inside="ภายในเครือข่าย Docker",
        how="กุญแจเกิดขึ้นอย่างไร (TLS 1.3)",
        a=("X25519", "ใช้กับเว็บอยู่แล้ววันนี้"), b=("ML-KEM-768", "มาตรฐาน NIST, FIPS 203"),
        mix=("ความลับทั้งสองค่า", "รวมเป็นกุญแจเดียว"), out=("AES-GCM หรือ ChaCha20", "เข้ารหัสข้อมูล"),
        why="ผู้โจมตีต้องทำลายให้ได้ทั้งสองส่วน จึงจะได้กุญแจ",
        notes=["ลูกข่ายที่ยังไม่รองรับแบบผสม ต่อได้เหมือนเดิมด้วย TLS 1.2 หรือ 1.3",
               "พอร์ต 8883 และ 9443 ยังไม่มีแบบผสม",
               "ใบรับรองและลายเซ็นยังเป็น RSA หรือ ECDSA"],
        lg=("แลกกุญแจแบบผสม (เมื่อลูกข่ายรองรับ)", "แลกกุญแจแบบเดิม")),
}


def draw(lang, theme):
    c, t, o = THEMES[theme], T[lang], []

    def text(x, y, s, size=16, fill="ink", weight=400, anchor="start"):
        o.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{c[fill]}" font-weight="{weight}" '
                 f'text-anchor="{anchor}">{escape(s)}</text>')

    def box(x, y, w, h, pair, fill="box", edge="edge", width=1.5):
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{c[fill]}" '
                 f'stroke="{c[edge]}" stroke-width="{width}"/>')
        text(x + w / 2, y + h / 2 - 3, pair[0], 18, "ink", 600, "middle")
        text(x + w / 2, y + h / 2 + 19, pair[1], 14.5, "mute", 400, "middle")

    def arrow(x1, y1, x2, y2, kind, via=None):
        col, wid, dash = {"pq": ("pq", 3.5, ""), "cl": ("line", 2, "7 6"), "in": ("line", 2, "")}[kind]
        d = f"M{x1} {y1} " + (f"H{via} V{y2} " if via else "") + f"H{x2 - (13 if kind == "pq" else 11)}" if y1 != y2 or not via else f"M{x1} {y1} H{x2 - (13 if kind == "pq" else 11)}"
        o.append(f'<path d="{d}" fill="none" stroke="{c[col]}" stroke-width="{wid}" stroke-linejoin="round" '
                 f'stroke-dasharray="{dash}" marker-end="url(#{col})"/>')

    o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
             f'font-family="Anuphan, Noto Sans Thai, system-ui, sans-serif">')
    o.append("<defs>" + "".join(
        f'<marker id="{k}" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="{m}" markerHeight="{m}" '
        f'orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0L10 5L0 10z" fill="{c[k]}"/></marker>'
        for k, m in (("pq", 14), ("line", 12))) + "</defs>")
    o.append(f'<rect width="{W}" height="{H}" fill="{c["bg"]}"/>')
    text(40, 52, t["title"], 28, "ink", 700)
    text(40, 84, t["sub"], 17, "mute")

    # legend
    ly = 120
    o.append(f'<path d="M40 {ly}H84" stroke="{c["pq"]}" stroke-width="3.5" marker-end="url(#pq)"/>')
    text(108, ly + 5, t["lg"][0], 15.5, "ink")
    o.append(f'<path d="M520 {ly}H564" stroke="{c["line"]}" stroke-width="2" stroke-dasharray="7 6" marker-end="url(#line)"/>')
    text(588, ly + 5, t["lg"][1], 15.5, "ink")

    top, step, bh = 178, 78, 58
    mid = [top + i * step + bh / 2 for i in range(6)]
    o.append(f'<rect x="624" y="148" width="736" height="{6 * step + 24}" rx="14" fill="{c["host"]}" '
             f'stroke="{c["edge"]}" stroke-width="1.5" stroke-dasharray="3 5"/>')
    text(1344, 171, t["host"], 15, "mute", 600, "end")

    for i, (name, use, port) in enumerate(t["rows"]):
        kind = "pq" if i < 4 else "cl"
        box(40, top + i * step, 270, bh, (name, use))
        arrow(310, mid[i], 660 if i != 4 else 1050, mid[i], kind)
        text(470, mid[i] - 11, port, 18, "ink", 700, "middle")
        text(470, mid[i] + 22, t["hy"] if i < 4 else t["cl"], 14.5, "pq" if i < 4 else "mute", 600 if i < 4 else 400, "middle")

    tall = step + bh
    box(660, top, 230, tall, t["nginx"], "pqbox", "pq", 2)
    box(660, top + 2 * step, 230, tall, t["edge"], "pqbox", "pq", 2)
    o.append(f'<rect x="674" y="{top + 2 * step + 12}" width="50" height="24" rx="12" fill="{c["newbox"]}" stroke="{c["new"]}"/>')
    text(699, top + 2 * step + 29, t["new"], 13.5, "new", 700, "middle")
    box(660, top + 5 * step, 230, bh, t["apisix"])
    box(1050, top, 270, tall, t["api"])
    box(1050, top + 2 * step, 270, 2 * step + bh, t["emqx"])
    arrow(890, top + tall / 2, 1050, top + tall / 2, "in")
    arrow(890, top + 2 * step + tall / 2, 1050, top + 2 * step + tall / 2, "in")
    text(966, top + 2 * step + tall / 2 - 12, "MQTT", 14.5, "mute", 400, "middle")
    # APISIX to the API: up the right side of the host, clear of EMQX
    y = top + 5 * step + bh / 2
    o.append(f'<path d="M890 {y}H1340V{top + tall / 2}H1331" fill="none" stroke="{c["line"]}" stroke-width="2" '
             f'stroke-linejoin="round" marker-end="url(#line)"/>')
    text(1110, y - 11, t["inside"], 14.5, "mute", 400, "middle")

    # how it works
    hy = 672
    text(40, hy + 20, t["how"], 20, "ink", 700)
    box(40, hy + 38, 250, 56, t["a"])
    box(40, hy + 108, 250, 56, t["b"], "pqbox", "pq", 2)
    box(370, hy + 73, 230, 56, t["mix"], "pqbox", "pq", 2)
    box(680, hy + 73, 230, 56, t["out"])
    for yy in (hy + 66, hy + 136):
        o.append(f'<path d="M290 {yy}H326V{hy + 101}H359" fill="none" stroke="{c["line"]}" stroke-width="2" '
                 f'stroke-linejoin="round" marker-end="url(#line)"/>')
    arrow(600, hy + 101, 680, hy + 101, "in")
    text(40, hy + 198, t["why"], 16, "ink", 600)
    yy = hy + 62
    for n in t["notes"]:
        o.append(f'<circle cx="958" cy="{yy - 5}" r="3.5" fill="{c["mute"]}"/>')
        line, lines = "", []
        for w in n.split(" "):
            if line and len(line) + len(w) > 46:
                lines.append(line)
                line = w
            else:
                line = (line + " " + w).strip()
        for part in lines + [line]:
            text(974, yy, part, 15)
            yy += 20
        yy += 12
    o.append("</svg>")
    return "\n".join(o)


if __name__ == "__main__":
    for lang in T:
        for theme in THEMES:
            with open(f"{sys.argv[1]}/hybrid-key-exchange.{lang}.{theme}.svg", "w", encoding="utf-8") as f:
                f.write(draw(lang, theme) + "\n")
