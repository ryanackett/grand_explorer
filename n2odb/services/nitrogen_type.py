"""Nitrogen Type (the broad category) derived from Nitrogen Form (the exact product as the paper writes it).

Contributors and the extraction supply only the form; the type follows from it. Rules are tried in order and the
first match wins, so a blend takes the category of its main N product: enhanced-efficiency products, urine and
manure first, then the specific synthetic products (UAN before urea and ammonium nitrate, calcium ammonium nitrate before
ammonium nitrate), and ammonium phosphate last because it is usually a P starter blended with the main N source.
A form naming only a product without N (superphosphate, potash, lime, a 0-x-x grade) gives None; a form naming
only a fertilizer grade or a generic word is 'Unknown' (N applied, product not stated); an unrecognised form gives
None, so the type is left for the contributor rather than guessed.
"""
from __future__ import annotations

import re

# (type, pattern) in priority order, matched case-insensitively on the normalized form; abbreviations that are
# also ordinary words ("CAN", "MAP", "AN"...) are matched in capitals only, with (?-i:...).
_RULES: tuple[tuple[str | None, str], ...] = (
    ("ESN", r"(?-i:\bESN\b)|polymer[- ]coated|coated urea|(?-i:\bPCU\b)|super ?u\b|agrotain|\bnbpt\b|limus"
            r"|\bdmpp\b|dimethylpyrazole|entec|vizura|nitrapyrin|n-serve|\binstinct\b|(?-i:\bDCD\b)|dicyandiamide"
            r"|eco-n\b|piadin|alzon|didin|nutri ?sphere|polyon|\bduration\b|inhibitor|stabili[sz]ed"
            r"|controlled[- ]release|slow[- ]release"),
    ("Urine", r"urine"),
    ("Manure", r"manure|slurry|litter|\bdung\b|feces|faeces|droppings|excreta|compost|biosolid|sewage"
               r"|sludge|digestate|effluent|lagoon|wastewater|(?-i:\bFYM\b)|guano|bone meal|blood meal"
               r"|feather meal|vinasse|poultry|chicken|swine|\bpigs?\b|\bhogs?\b|cattle|dairy|livestock"
               r"|animal waste|organic fertili[sz]er"),
    ("Cover Crop", r"cover crop|green manure|crop residue|legume|clover|vetch|lupin"),
    ("Foliar", r"foliar|macro ?pro"),
    ("UAN", r"(?-i:\bUAN\b)|\buan\b|\buran\b|urea[- ]ammonium[- ]nitrate|\b(?:28|30|32)-0-0\b"),
    ("CAN", r"calcium ammonium nitrate|(?-i:\bCAN\b)|nitrochalk|\b27-0-0\b"),
    ("Anhydrous Ammonia", r"anhydrous|anhyrous|\bnh3\b|(?-i:\bAA\b)|\b82-0-0\b"),
    ("Ammonium Sulfate", r"ammonium[- ]sulfate|(?-i:\bAS\b|\bSOA\b)|nh42so4|\b21-0-0\b"),
    ("Ammonium Nitrate", r"ammonium[- ]nitrate|(?-i:\bAN\b)|nh4no3|\b3[34](?:\.5)?-0-0\b"),
    ("Nitrate", r"calcium nitrate|potassium nitrate|sodium nitrate|kno3|nano3|cano32|nitrate of soda"
                r"|chilean nitrate|chile saltpet|saltpet|\b15(?:\.5)?-0-0\b"),
    ("Urea", r"urea|conh22|\b4[56]-0-0\b"),
    ("Ammonia", r"aqua ammonia|aqueous ammonia|ammonium hydroxide"),
    ("Ammonium Phosphate", r"ammonium (?:poly)?phosphate|(?-i:\bDAP\b|\bMAP\b|\bAPP\b)|nh4h2po4|nh42hpo4"
                           r"|\b(?:10-34-0|11-52-0|18-46-0|11-37-0|11-48-0|16-20-0)\b"),
    # Products without N: no type.
    (None, r"superphosphate|super phosphate|(?-i:\bTSP\b|\bSSP\b|\bMOP\b)|potash|muriate|potassium chloride"
           r"|\blime\b|limestone|gypsum|\b0-\d+(?:\.\d+)?-\d+(?:\.\d+)?\b|\bno n\b"),
    # Only a grade (e.g. 6-24-24, NPK 4:30:16) or a generic word: N was applied, the product isn't stated.
    ("Unknown", r"\b[1-9]\d*(?:\.\d+)?-\d+(?:\.\d+)?-\d+(?:\.\d+)?\b|\bnpk\b|starter|compound|blend|granular"
                r"|mineral|synthetic|inorganic|fertili[sz]er|not stated|not specified|unspecified|unknown"),
)
_COMPILED = tuple((t, re.compile(p, re.IGNORECASE)) for t, p in _RULES)


def _normalize(form: str) -> str:
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(form))  # joined words: "UreaDMPP" -> "Urea DMPP"
    s = re.sub(r"sulphate", "sulfate", s, flags=re.IGNORECASE)
    s = re.sub(r"[()\[\]]", "", s)  # formulas: "(NH4)2SO4" -> "NH42SO4", "Ca(NO3)2" -> "CaNO32"
    s = re.sub(r"[^A-Za-z0-9.+\- ]+", " ", s)  # punctuation, including the ':' of "4:30:16", to spaces
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"(?<=\d) (?=\d)", "-", s)  # "4 30 16", "Liquid 9 18 9" -> grades 4-30-16, 9-18-9


def type_for_form(form) -> str | None:
    """The Nitrogen Type for a Nitrogen Form, or None when the form is blank, has no N or isn't recognised."""
    if not form or not str(form).strip():
        return None
    s = _normalize(form)
    for ntype, pattern in _COMPILED:
        if pattern.search(s):
            return ntype
    return None
