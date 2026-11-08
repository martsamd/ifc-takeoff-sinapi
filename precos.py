"""
precos.py — Preço SINAPI por estado, com cache local.

O mesmo insumo custa diferente em cada UF. Este módulo resolve código + estado
em preço, busca na fonte quando não tem em cache e guarda em SQLite para não
repetir a consulta.

Fonte: sinapi.eng.br (dados públicos do SINAPI), tabela ISD — sem desoneração.
Referência padrão: 2026-06.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import lxml.html
import requests

AQUI = Path(__file__).parent
CACHE = AQUI / "precos_cache.db"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
DATA_REF = "2026-06-01"

# código usado pelo sinapi.eng.br -> UF
ESTADOS = {
    "AC": 1, "AL": 2, "AM": 3, "AP": 4, "BA": 5, "CE": 6, "DF": 7, "ES": 8,
    "GO": 9, "MA": 10, "MG": 11, "MS": 12, "MT": 13, "PA": 14, "PB": 15,
    "PE": 16, "PI": 17, "PR": 18, "RJ": 19, "RN": 20, "RO": 21, "RR": 22,
    "RS": 23, "SC": 24, "SE": 25, "SP": 26, "TO": 27,
}


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(CACHE)
    con.execute("""CREATE TABLE IF NOT EXISTS precos (
        codigo TEXT, uf TEXT, descricao TEXT, unidade TEXT, preco REAL,
        referencia TEXT, PRIMARY KEY (codigo, uf))""")
    return con


def _buscar(codigo: str, uf: str) -> dict | None:
    """Consulta a fonte e extrai descrição, unidade e total da composição."""
    if uf not in ESTADOS:
        raise ValueError(f"UF desconhecida: {uf}")
    try:
        r = requests.get("https://sinapi.eng.br/composicao.php",
                         params={"Composicao": codigo, "Estado": ESTADOS[uf],
                                 "Tabela": 0, "Data": DATA_REF},
                         headers=H, timeout=30)
    except Exception:                              # noqa: BLE001
        return None
    doc = lxml.html.fromstring(r.text)
    desc = uni = total = None
    for tr in doc.xpath("//tr"):
        cels = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
        if len(cels) < 6:
            continue
        if cels[1] == "Total:":
            total = cels[5]
        elif not cels[0] and cels[1] and len(cels[1]) > 20 and desc is None:
            desc, uni = cels[1], cels[3]
    if not desc or not total or "inexistente" in desc.lower():
        return None
    try:
        preco = float(total.replace(".", "").replace(",", "."))
    except ValueError:
        return None
    return {"codigo": codigo, "uf": uf, "descricao": desc[:180],
            "unidade": uni or "", "preco": preco, "referencia": DATA_REF[:7]}


def preco(codigo: str, uf: str = "SP", usar_cache: bool = True) -> dict | None:
    con = _db()
    if usar_cache:
        linha = con.execute(
            "SELECT descricao, unidade, preco, referencia FROM precos "
            "WHERE codigo=? AND uf=?", (str(codigo), uf)).fetchone()
        if linha:
            con.close()
            return {"codigo": codigo, "uf": uf, "descricao": linha[0],
                    "unidade": linha[1], "preco": linha[2], "referencia": linha[3]}
    dado = _buscar(str(codigo), uf)
    if dado:
        con.execute("INSERT OR REPLACE INTO precos VALUES (?,?,?,?,?,?)",
                    (dado["codigo"], dado["uf"], dado["descricao"], dado["unidade"],
                     dado["preco"], dado["referencia"]))
        con.commit()
        time.sleep(0.4)                            # não martelar a fonte
    con.close()
    return dado


def tabela(uf: str, codigos: list[str]) -> dict[str, dict]:
    """Resolve vários códigos de uma vez."""
    saida = {}
    for c in codigos:
        d = preco(c, uf)
        if d:
            saida[c] = d
    return saida


if __name__ == "__main__":
    for uf in ("SP", "BA", "RS"):
        print(f"\n=== {uf} ===")
        for cod in ("103346", "87878", "87529", "92765"):
            d = preco(cod, uf)
            if d:
                print(f"  {cod:<8}{d['preco']:>10.2f}  {d['unidade']:<4}{d['descricao'][:58]}")
