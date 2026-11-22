"""Script cases ported as data from the generation-5 repo (`akshara_rebuild/tests/`), run against this
repo's own code. Only the cases were ported, not the old code. Each case names the old test or page it
came from.
"""

from __future__ import annotations

import unicodedata

import pytest

from akshara.core.hashes import nfc_text
from akshara.core.tags import extract_inline_markers, parse_tagged_text
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography


def _blk(text: str, page: int = 1, idx: int = 1) -> dict:
    _, plain, _ = parse_tagged_text(text)
    return {
        "block_id": f"p{page:04d}-b{idx:04d}",
        "page_number": page,
        "reading_order": idx,
        "type": "body",
        "bbox": [80, 100, 900, 300],
        "tagged_text": text,
        "plain_text": plain,
    }


def _flags(texts: list[str], scripts: list[str]) -> set[str]:
    blocks = [_blk(t, page=i + 1) for i, t in enumerate(texts)]
    return {it.category for it in validate_scripts_and_orthography(blocks, declared_scripts=scripts)}


_ALARMS = {"script_anomaly", "script_garble", "fused_indic_scripts"}


# --- Text must survive normalization unchanged (Rule 4: diplomatic fidelity) ---

SURVIVES_NFC = [
    # (text, origin)
    ("بعص انهار جيحون", "test_bidi: undotted Arabic as printed must stay undotted"),
    ("گجرانی کلکرانی", "history-of-india-vol-v: Persian keheh/yeh must not become Arabic ك/ي"),
    ("کشمیری کہاوت", "test_script_consistency: Perso-Arabic Kashmiri"),
    ("उदराछ नहों गैल", "test_script_proof / behar glyph lines: Devanagari as printed"),
    ("करलोँ खाईँ परिकाईँ लड़िका", "behar-proverbs p83: chandrabindu, not anusvara"),
    ("ಅಚ್ಚು ಮಾಡುವವರ ಕೈಕೊಳೆಯಾಗದಷ್ಟು ಸಭ್ಯವಾದ ಕನ್ನಡ ಶೈಲಿ.", "test_garble_script_aware: Kannada viramas"),
    ("কাহারে আমি কব", "gitanjali p10: Bengali"),
    ("தமிழ் ilakkiyam", "test_witness_unicode: Tamil with transliteration"),
    ("Ab tih ṭoṭh bab tih ṭoṭh.", "test_script_conformance: Knowles Kashmiri"),
    ("Hurih hĕn wurih kyah tah dúnas ?", "glyph lines K: e-breve, not e-caron"),
    ("ſome of the jewels ſet in vaſes", "ferishta_long_s seed: long s kept"),
    ("THERMOPYLÆ Thermopylæ", "derozio p84: lexical ligature kept"),
    ("Viviṁśa Vyâsa Mârkaṇḍeya", "alberuni index / glyph lines"),
]


@pytest.mark.parametrize(("text", "origin"), SURVIVES_NFC, ids=[o.split(":")[0] for _, o in SURVIVES_NFC])
def test_scripts_survive_normalization(text: str, origin: str):
    assert nfc_text(text) == unicodedata.normalize("NFC", text), origin


def test_nukta_survives_normalization():
    """test_witness_unicode: `मेज़` keeps its nukta whether typed precomposed or decomposed."""
    for form in ("मेज़", "मेज़"):
        assert "़" in unicodedata.normalize("NFD", nfc_text(form))


def test_nfd_input_becomes_nfc_and_keeps_the_dot_below():
    """test_script_conformance: NFD `Ábas andar kranḍ.` is a form problem, not a lost mark."""
    nfd = unicodedata.normalize("NFD", "Ábas andar kranḍ.")
    assert nfc_text(nfd) == "Ábas andar kranḍ."


# --- Legitimate scholarly text must not raise script alarms ---

LEGIT = [
    (
        ["Ab tih ṭoṭh bab tih ṭoṭh.", "Dĕminen koṅg.", "Paṇḍit kaṇh broṇt Kashmírí Hindús."],
        ["Latin"],
        "Knowles romanization",
    ),
    (["saṃskṛta śāstra ṛṣi jñāna Viṣṇu.", "paṅkti aṅga saṅgha"], ["Latin"], "IAST incl. velar nasal"),
    (["The verse स हि गगनविहारी कल्पते is quoted."], ["Latin", "Devanagari"], "quoted Devanagari"),
    (["The word கதை (story) appears."], ["Latin", "Tamil"], "quoted Tamil"),
    (["The title کتاب پاني is Persian."], ["Latin", "Arabic"], "quoted Arabic/Persian"),
    (["किसी करे की मूँछ किसी करे की दाढ़ी बराबर नहीं होती"], ["Devanagari"], "Devanagari matras"),
    (["ಅಕ್ಕತಂಗಿಯರಿಗಿರುವ ಪ್ರೀತಿ, ಅಥವಾ ಅದಕ್ಕೆ ಸಮವಾದುದ್ದು ಎಂಬ ಅರ್ಥ."], ["Kannada"], "Kannada"),
    (["लँगटा नाचे फाटे का Langta nāche"], ["Latin", "Devanagari"], "Devanagari with transliteration"),
    (["अगनवाँ aganwāñ, 394.", "अदरा adra, 447, 448, 449, 450."], ["Latin", "Devanagari"], "Behar verbal index"),
    (["Sárangpúr and گجرانی", "Śiva and Ἀλέξανδρος"], ["Latin", "Arabic", "Greek"], "publication fidelity"),
    (
        ["শুধাই সুবর্ণে তার বসিবার ঘর।", "সূর্য্যের সমানরূপ করে ঝিকিমিকি॥"],
        ["Latin", "Bengali"],
        "Bengali verse with shared Indic danda/double-danda",
    ),
]


@pytest.mark.parametrize(("texts", "scripts", "origin"), LEGIT, ids=[x[2] for x in LEGIT])
def test_legitimate_scholarly_text_raises_no_alarm(texts: list[str], scripts: list[str], origin: str):
    assert not (_flags(texts, scripts) & _ALARMS), origin


# --- Model garbage that must be caught ---

GARBAGE = [
    (["AHARGAᅆA"], ["Latin"], "Hangul jamo for Ṇ (alberuni ch. LII)"),
    (["Sanskṛit guᅇī"], ["Latin"], "Hangul for ṇ (modern-india p63)"),
    (["कह भڈुर सुन भडुरी परबत उपजय सार"], ["Devanagari"], "Arabic letter inside a Devanagari word"),
    (["ಕನ್́ನಡ ಶೈಲ́ಿ ಸಭ್́ಯ ಪದ́ಕೋಶ"], ["Kannada"], "Latin acute sprayed on Kannada"),
    (["Tippoо Sultаn"], ["Latin"], "Cyrillic homoglyphs in a Latin name"),
]


@pytest.mark.parametrize(("texts", "scripts", "origin"), GARBAGE, ids=[x[2] for x in GARBAGE])
def test_model_garbage_is_flagged(texts: list[str], scripts: list[str], origin: str):
    assert _flags(texts, scripts) & _ALARMS, origin


# --- Footnote callouts next to non-Latin text ---


def test_callouts_after_devanagari_and_arabic_are_found():
    assert extract_inline_markers("उदराछ<sup>1</sup> and بعص<sup>2</sup>") == ["1", "2"]
