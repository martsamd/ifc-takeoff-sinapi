"""
execucao_view.py — Desenha o plano de execução: planta com vãos e vergas,
sequência de assentamento e tabela de fiadas.

HTML autocontido (SVG embutido, sem CDN), para abrir no navegador ou imprimir.
"""
from __future__ import annotations

import json
from pathlib import Path


def planta_svg(plano: dict, largura=920, altura=660) -> str:
    paredes = plano["paredes"]
    xs = [p[0] for w in paredes for p in (w["inicio"], w["fim"])]
    ys = [p[1] for w in paredes for p in (w["inicio"], w["fim"])]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    margem = 64
    esc = min((largura - 2 * margem) / max(x1 - x0, 1e-6),
              (altura - 2 * margem) / max(y1 - y0, 1e-6))

    def px(x): return margem + (x - x0) * esc
    def py(y): return altura - margem - (y - y0) * esc

    S = [f'<svg viewBox="0 0 {largura} {altura}" width="100%" '
         f'style="background:#fff;border:1px solid #dde3e9;border-radius:10px">']

    for w in paredes:
        (xa, ya), (xb, yb) = w["inicio"], w["fim"]
        esp = max(w["espessura"] * esc, 6)
        if w["eixo"] == "X":
            X, Y = px(min(xa, xb)), py(ya) - esp / 2
            W, H = abs(px(xb) - px(xa)), esp
        elif w["eixo"] == "Y":
            X, Y = px(xa) - esp / 2, py(max(ya, yb))
            W, H = esp, abs(py(ya) - py(yb))
        else:
            continue

        cor = "#2f3b46" if "extern" in w["tipo"].lower() else "#8a6a3f"
        S.append(f'<rect x="{X:.1f}" y="{Y:.1f}" width="{W:.1f}" height="{H:.1f}" '
                 f'fill="{cor}" opacity="0.88" rx="1"/>')

        # vãos: apaga o trecho da parede e desenha o contorno
        for v in w["vaos"]:
            if v["offset"] is None:
                continue
            a, b = v["offset"], v["offset"] + v["largura"]
            if w["eixo"] == "X":
                gx, gy, gw, gh = px(min(xa, xb) + a), Y, (b - a) * esc, H
            else:
                gx, gy, gw, gh = X, py(max(ya, yb)) + (w["comprimento"] - b) * esc, W, (b - a) * esc
            S.append(f'<rect x="{gx:.1f}" y="{gy:.1f}" width="{gw:.1f}" height="{gh:.1f}" '
                     f'fill="#fff" stroke="#c0392b" stroke-width="1.2" stroke-dasharray="4 3"/>')

        # verga / contraverga: linha tracejada atravessando o vão com o apoio
        for vg in w["vergas"]:
            a = vg["inicio"]
            b = a + vg["comprimento"]
            cor_v = "#c0392b" if vg["tipo"] == "verga" else "#7b4b9e"
            if w["eixo"] == "X":
                gx = px(min(xa, xb) + a)
                gy = Y + H / 2
                S.append(f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{gx + (b-a)*esc:.1f}" '
                         f'y2="{gy:.1f}" stroke="{cor_v}" stroke-width="2.6" '
                         f'stroke-linecap="round"/>')
            else:
                gy = py(max(ya, yb)) + (w["comprimento"] - b) * esc
                gx = X + W / 2
                S.append(f'<line x1="{gx:.1f}" y1="{gy:.1f}" x2="{gx:.1f}" '
                         f'y2="{gy + (b-a)*esc:.1f}" stroke="{cor_v}" stroke-width="2.6" '
                         f'stroke-linecap="round"/>')

        # número da sequência
        if w["eixo"] == "X":
            cx, cy = X + W / 2, Y + H / 2
        else:
            cx, cy = X + W / 2, Y + H / 2
        S.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="13" fill="#fff" '
                 f'stroke="#1f3b57" stroke-width="2"/>')
        S.append(f'<text x="{cx:.1f}" y="{cy+4:.1f}" text-anchor="middle" '
                 f'font-family="Arial" font-size="13" font-weight="700" '
                 f'fill="#1f3b57">{w["sequencia"]}</text>')

        # seta do sentido de assentamento
        if w["eixo"] == "X":
            S.append(f'<line x1="{X-22:.1f}" y1="{cy:.1f}" x2="{X-8:.1f}" y2="{cy:.1f}" '
                     f'stroke="#1f3b57" stroke-width="1.6"/>')
            S.append(f'<polygon points="{X-8:.1f},{cy:.1f} {X-16:.1f},{cy-4:.1f} '
                     f'{X-16:.1f},{cy+4:.1f}" fill="#1f3b57"/>')
        else:
            S.append(f'<line x1="{cx:.1f}" y1="{Y+H+22:.1f}" x2="{cx:.1f}" y2="{Y+H+8:.1f}" '
                     f'stroke="#1f3b57" stroke-width="1.6"/>')
            S.append(f'<polygon points="{cx:.1f},{Y+H+8:.1f} {cx-4:.1f},{Y+H+16:.1f} '
                     f'{cx+4:.1f},{Y+H+16:.1f}" fill="#1f3b57"/>')

    # legenda
    leg = (("Verga", "#c0392b"), ("Contraverga", "#7b4b9e"))
    for i, (nome, cor) in enumerate(leg):
        y = altura - 26 - i * 16
        S.append(f'<line x1="{largura-180}" y1="{y}" x2="{largura-150}" y2="{y}" '
                 f'stroke="{cor}" stroke-width="3"/>')
        S.append(f'<text x="{largura-142}" y="{y+4}" font-family="Arial" font-size="11" '
                 f'fill="#6b7785">{nome}</text>')

    S.append(f'<text x="{margem}" y="{altura-22}" font-family="Arial" font-size="12" '
             f'fill="#6b7785">{len(paredes)} paredes · '
             f'{sum(p["comprimento"] for p in paredes):.1f} m · '
             f'{plano["total_blocos"]} blocos · {plano["total_vaos"]} vãos</text>')
    S.append("</svg>")
    return "".join(S)




CORES_PECA = {"inteiro": "#eee8dc", "meio": "#f2b134", "bolacha": "#d97706"}


def elevacao_svg(parede: dict, largura=920, altura=330) -> str:
    """Elevação da parede: fiadas, vãos, verga e contraverga na altura real."""
    comp = parede["comprimento"]
    alt = parede["altura"]
    margem_x, margem_y = 46, 40
    esc = min((largura - 2 * margem_x) / comp, (altura - 2 * margem_y) / alt)

    def px(x): return margem_x + x * esc
    def py(z): return altura - margem_y - z * esc

    S = [f'<svg viewBox="0 0 {largura} {altura}" width="100%" '
         f'style="background:#fff;border:1px solid #dde3e9;border-radius:10px">']
    # corpo da parede
    S.append(f'<rect x="{px(0):.1f}" y="{py(alt):.1f}" width="{comp*esc:.1f}" '
             f'height="{alt*esc:.1f}" fill="#f4f1ec" stroke="#c9c2b6" stroke-width="1"/>')

    # fiadas: linha horizontal por curso, e os blocos como traços verticais
    for fi in parede["fiadas"]:
        z = fi["z"]
        S.append(f'<line x1="{px(0):.1f}" y1="{py(z):.1f}" x2="{px(comp):.1f}" '
                 f'y2="{py(z):.1f}" stroke="#ddd6c9" stroke-width="0.8"/>')
        for b in fi["posicoes"]:
            cor = CORES_PECA.get(b["tipo"], "#e8e2d5")
            x0, x1 = px(b["offset"]), px(b["offset"] + b["comprimento"])
            S.append(f'<rect x="{x0+0.6:.1f}" y="{py(z+0.19)+0.6:.1f}" '
                     f'width="{max(x1-x0-1.2, 0.8):.1f}" height="{0.19*esc-1.2:.1f}" '
                     f'fill="{cor}" stroke="#c9c2b6" stroke-width="0.4"/>')

    # vãos
    for v in parede["vaos"]:
        if v["offset"] is None:
            continue
        S.append(f'<rect x="{px(v["offset"]):.1f}" y="{py(v["topo"]):.1f}" '
                 f'width="{v["largura"]*esc:.1f}" height="{v["altura"]*esc:.1f}" '
                 f'fill="#fff" stroke="#c0392b" stroke-width="1.4" stroke-dasharray="5 3"/>')
        S.append(f'<text x="{px(v["offset"] + v["largura"]/2):.1f}" '
                 f'y="{py(v["topo"]) - 6:.1f}" text-anchor="middle" font-family="Arial" '
                 f'font-size="10.5" fill="#c0392b">{v["nome"]}</text>')

    # vergas e contravergas como faixas na altura real
    for vg in parede["vergas"]:
        cor = "#c0392b" if vg["tipo"] == "verga" else "#7b4b9e"
        x0, x1 = vg["inicio"], vg["inicio"] + vg["comprimento"]
        y = py(vg["z"] + 0.19)
        S.append(f'<rect x="{px(x0):.1f}" y="{y:.1f}" width="{(x1-x0)*esc:.1f}" '
                 f'height="{0.19*esc:.1f}" fill="{cor}" opacity="0.55"/>')
        S.append(f'<text x="{px(x1) + 6:.1f}" y="{y + 0.19*esc/2 + 3:.1f}" '
                 f'font-family="Arial" font-size="10" fill="{cor}">{vg["tipo"]}</text>')

        # vergalhão: entra além da canaleta até cumprir a ancoragem da NBR 6118
        lb = vg.get("ancoragem_m")
        if lb:
            a = vg["inicio"] + vg["apoio_m"] - lb
            b = a + vg["comprimento_armadura"]
            yy = y - 3
            S.append(f'<line x1="{px(a):.1f}" y1="{yy:.1f}" x2="{px(b):.1f}" y2="{yy:.1f}" '
                     f'stroke="#1b232a" stroke-width="1.8" stroke-dasharray="7 3"/>')
            for xx in (px(a), px(b)):
                S.append(f'<line x1="{xx:.1f}" y1="{yy-3:.1f}" x2="{xx:.1f}" y2="{yy+3:.1f}" '
                         f'stroke="#1b232a" stroke-width="1.8"/>')
            if vg.get("saldo_armadura", 0) < -0.001:
                S.append(f'<text x="{px(b) + 4:.1f}" y="{yy - 3:.1f}" font-family="Arial" '
                         f'font-size="9.5" fill="#b3261e">+{-vg["saldo_armadura"]*50:.1f} cm/lado</text>')

    # legenda das peças
    for i, (nome, cor) in enumerate((("bloco inteiro", "#eee8dc"),
                                     ("meio bloco", "#f2b134"),
                                     ("bolacha (corte)", "#d97706"))):
        y = 16 + i * 14
        S.append(f'<rect x="{largura-190}" y="{y-8}" width="12" height="9" fill="{cor}" '
                 f'stroke="#c9c2b6" stroke-width="0.6"/>')
        S.append(f'<text x="{largura-172}" y="{y}" font-family="Arial" font-size="10.5" '
                 f'fill="#6b7785">{nome}</text>')
    y = 16 + 3 * 14
    S.append(f'<line x1="{largura-190}" y1="{y-4}" x2="{largura-170}" y2="{y-4}" '
             f'stroke="#1b232a" stroke-width="1.8" stroke-dasharray="7 3"/>')
    S.append(f'<text x="{largura-166}" y="{y}" font-family="Arial" font-size="10.5" '
             f'fill="#6b7785">vergalhão (ancoragem)</text>')

    # eixos
    S.append(f'<line x1="{px(0):.1f}" y1="{py(0):.1f}" x2="{px(comp):.1f}" y2="{py(0):.1f}" '
             f'stroke="#6b7785" stroke-width="1.2"/>')
    S.append(f'<line x1="{px(0):.1f}" y1="{py(0):.1f}" x2="{px(0):.1f}" y2="{py(alt):.1f}" '
             f'stroke="#6b7785" stroke-width="1.2"/>')
    S.append(f'<text x="{px(comp/2):.1f}" y="{altura-12}" text-anchor="middle" '
             f'font-family="Arial" font-size="11" fill="#6b7785">{comp:.2f} m</text>')
    S.append(f'<text x="14" y="{py(alt/2):.1f}" font-family="Arial" font-size="11" '
             f'fill="#6b7785" transform="rotate(-90 14 {py(alt/2):.1f})" '
             f'text-anchor="middle">{alt:.2f} m</text>')
    S.append("</svg>")
    return "".join(S)

def tabela_fiadas(plano: dict, indice=0) -> str:
    p = plano["paredes"][indice]
    linhas = []
    for f in p["fiadas"][:9]:
        marca = "interrompida" if f["vaos_nesta_fiada"] else "—"
        linhas.append(f"<tr><td>{f['fiada']}</td><td>{f['z']:.2f}</td>"
                      f"<td>{f['blocos']}</td><td>{f['deslocamento_inicial']:.3f}</td>"
                      f"<td>{f['meios']}</td><td>{f['bolachas']}</td><td>{marca}</td></tr>")
    resto = len(p["fiadas"]) - 9
    if resto > 0:
        linhas.append(f'<tr><td colspan="6" style="color:#6b7785">+ {resto} fiadas no CSV</td></tr>')
    return ("<table><thead><tr><th>Fiada</th><th>Z (m)</th><th>Blocos</th>"
            "<th>Desloc.</th><th>Meios</th><th>Bolachas</th><th>Vão</th></tr></thead><tbody>"
            + "".join(linhas) + "</tbody></table>")


def tabela_vergas(plano: dict) -> str:
    linhas = []
    for p in plano["paredes"]:
        for v in p["vergas"]:
            cor = "#c0392b" if v["tipo"] == "verga" else "#7b4b9e"
            alerta = ("<span style='color:#b3261e;font-weight:600'>curta</span>"
                      if v.get("saldo_armadura", 0) < 0 else "")
            linhas.append(
                f"<tr><td>{p['nome']}</td><td style='color:{cor};font-weight:600'>"
                f"{v['tipo']}</td><td>{v['vao']}</td><td>{v['comprimento']:.2f}</td>"
                f"<td>{v.get('comprimento_armadura', 0):.2f}</td>"
                f"<td>{v.get('ancoragem_m', 0)*100:.1f} cm {alerta}</td>"
                f"<td>{v['z']:.2f}</td><td>{v['canaletas']}</td><td>{v['aco_kg']:.2f}</td></tr>")
    return ("<table><thead><tr><th>Parede</th><th>Tipo</th><th>Vão</th>"
            "<th>Canaleta (m)</th><th>Armadura (m)</th><th>Ancoragem</th>"
            "<th>Z (m)</th><th>Canaletas</th><th>Aço (kg)</th></tr></thead><tbody>"
            + "".join(linhas) + "</tbody></table>")


def montar(plano: dict, destino: Path) -> Path:
    alvo = max(plano["paredes"], key=lambda p: (len(p["vaos"]), p["comprimento"]))
    i_alvo = plano["paredes"].index(alvo)
    sequencia = "".join(
        f'<li><strong>{p["nome"]}</strong> — {p["comprimento"]:.2f} m · bloco {p["bloco"]} · '
        f'{p["total_blocos"]} blocos · {len(p["vaos"])} vão(s)</li>'
        for p in plano["paredes"])

    html = f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<title>Plano de execução — {plano['arquivo']}</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;padding:28px;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;
color:#1b232a;background:#f7f9fb}}
.wrap{{max-width:1150px;margin:0 auto}}
h1{{font-size:22px;margin:0 0 4px}}
.sub{{color:#6b7785;font-size:13px;margin:0 0 20px}}
.grid{{display:grid;grid-template-columns:1.5fr 1fr;gap:20px;align-items:start}}
.card{{background:#fff;border:1px solid #dde3e9;border-radius:12px;padding:18px;
margin-bottom:18px}}
h2{{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:#1f3b57;
margin:0 0 12px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}
th{{text-align:left;font-size:10.5px;text-transform:uppercase;color:#6b7785;
border-bottom:1px solid #dde3e9;padding:6px 4px}}
td{{padding:5px 4px;border-bottom:1px solid #f0f3f6}}
ol{{margin:0;padding-left:20px;font-size:13px;line-height:1.8}}
.kpi{{display:flex;gap:12px;margin-bottom:18px;flex-wrap:wrap}}
.kpi div{{background:#fff;border:1px solid #dde3e9;border-radius:10px;padding:11px 15px;
min-width:104px}}
.kpi b{{display:block;font-size:19px;color:#1f3b57}}
.kpi span{{font-size:10.5px;color:#6b7785;text-transform:uppercase;letter-spacing:.04em}}
</style></head><body><div class="wrap">
<h1>Plano de execução</h1>
<p class="sub">{plano['arquivo']} · coordenadas de obra em metros · junta de 1 cm ·
apoio de verga de 30 cm</p>
<div class="kpi">
  <div><b>{plano['total_paredes']}</b><span>paredes</span></div>
  <div><b>{plano['total_vaos']}</b><span>vãos</span></div>
  <div><b>{plano['total_blocos']}</b><span>blocos</span></div>
  <div><b>{plano['total_vergas']}</b><span>vergas</span></div>
  <div><b>{plano['total_contravergas']}</b><span>contravergas</span></div>
  <div><b>{plano['canaletas']}</b><span>canaletas</span></div>
  <div><b>{plano.get('total_meios', 0)}</b><span>meios blocos</span></div>
  <div><b>{plano.get('total_bolachas', 0)}</b><span>bolachas</span></div>
</div>
<div class="grid">
  <div class="card">
    <h2>Planta — vãos e vergas</h2>
    {planta_svg(plano)}
  </div>
  <div>
    <div class="card">
      <h2>Ordem de execução</h2>
      <ol>{sequencia}</ol>
    </div>
    <div class="card">
      <h2>Fiadas — {alvo['nome']}</h2>
      {tabela_fiadas(plano, i_alvo)}
    </div>
  </div>
</div>
<div class="card">
  <h2>Elevação — {alvo['nome']}</h2>
  {elevacao_svg(alvo)}
</div>
<div class="card">
  <h2>Vergas e contravergas</h2>
  {tabela_vergas(plano)}
</div>
</div></body></html>"""
    destino.write_text(html, encoding="utf-8")
    return destino


if __name__ == "__main__":
    import sys
    alvo = Path(sys.argv[1] if len(sys.argv) > 1 else "execucao/execucao.json")
    plano = json.loads(alvo.read_text(encoding="utf-8"))
    print("gerado:", montar(plano, alvo.parent / "plano_execucao.html"))
