# app/utils/normalizacao.py
import re
import unicodedata
from typing import Set, Tuple

Medida = Tuple[str, float]

ABREV = {
    "qdro": "quadro", "prt": "preto", "az": "azul", "vd": "verde", "vm": "vermelho",
    "bco": "branco", "un": "unidade", "uni": "unidade", "unid": "unidade", "und": "unidade",
    "esp": "espiral", "fls": "folhas", "cx": "caixa", "pct": "pacote", "rl": "rolo",
    "lt": "lata", "ref": "referencia",
}

_RE_JUNTA_UNIDADE = re.compile(r"(\d)\s+(ml|litros?|lt|l|gr|g|kg|mm|cm|m)\b")
_RE_MEDIDA = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|litros?|lt|l|gr|g|kg|mm|cm|m|folhas|fls|fl)\b")


def _sem_acento(txt: str) -> str:
    return unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode()


def normalizar(txt: str) -> str:
    """Minúsculas, sem acento, abreviações expandidas, unidades coladas ao número."""
    txt = _sem_acento(str(txt or "").lower())
    txt = re.sub(r"\bp/", "para ", txt)
    txt = re.sub(r"(\d),(\d)", r"\1.\2", txt)
    txt = _RE_JUNTA_UNIDADE.sub(r"\1\2", txt)
    tokens = []
    for t in re.split(r"[^\w.]+", txt):
        t = t.strip(".")
        if t:
            tokens.append(ABREV.get(t, t))
    return " ".join(tokens)


def extrair_medidas(txt: str) -> Set[Medida]:
    """Extrai medidas normalizadas: volume em ml, massa em g, comprimento em mm, folhas em fls."""
    txt = _sem_acento(str(txt or "").lower())
    medidas: Set[Medida] = set()
    for num, un in _RE_MEDIDA.findall(txt):
        v = float(num.replace(",", "."))
        if un in ("l", "lt", "litro", "litros"):
            un, v = "ml", v * 1000
        elif un == "kg":
            un, v = "g", v * 1000
        elif un == "gr":
            un = "g"
        elif un == "cm":
            un, v = "mm", v * 10
        elif un in ("folhas", "fls", "fl"):
            un = "fls"
        medidas.add((un, round(v, 3)))
    return medidas


def medidas_compativeis(pedido: Set[Medida], candidato: Set[Medida]) -> bool:
    """False se existe a mesma unidade nos dois lados e nenhum valor coincide (ex.: 5L x 500ml)."""
    if not pedido or not candidato:
        return True
    for un in {u for u, _ in pedido}:
        vp = {v for u, v in pedido if u == un}
        vc = {v for u, v in candidato if u == un}
        if vc and not (vp & vc):
            return False
    return True
