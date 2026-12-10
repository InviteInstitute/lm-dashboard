"""XML -> block AST parsing: fields, shadow handling, nesting, and the
workspace-XML extraction helper."""

from learner_models import extract_workspace_xml, xml_to_block_ast


def test_empty_input_yields_empty_ast():
    out = xml_to_block_ast("")
    assert out == {"nodes": {}, "edges": [], "roots": []}


def test_single_block_with_field():
    xml = '<xml><block type="motor_on" id="b1"><field name="PORT">A</field></block></xml>'
    out = xml_to_block_ast(xml)
    assert out["roots"] == ["b1"]
    assert out["nodes"]["b1"]["type"] == "motor_on"
    assert out["nodes"]["b1"]["fields"]["PORT"] == "A"


def test_nested_block_creates_edge():
    xml = (
        '<xml><block type="events_whenStarted" id="a">'
        '<next><block type="motor_on" id="b"></block></next></block></xml>'
    )
    out = xml_to_block_ast(xml)
    assert out["roots"] == ["a"]
    assert {"source": "a", "target": "b", "edge_type": "next", "slot": None, "order": 0} in out[
        "edges"
    ]


def test_shadow_value_becomes_a_field_of_its_block():
    xml = (
        '<xml><block type="math_arithmetic" id="a">'
        '<value name="A"><shadow type="math_number" id="s">'
        '<field name="NUM">100</field></shadow></value></block></xml>'
    )
    out = xml_to_block_ast(xml)
    # the shadow is not a node, but the value typed into it is kept on its block
    assert list(out["nodes"]) == ["a"] and out["edges"] == []
    assert out["nodes"]["a"]["fields"] == {"A.NUM": "100"}


def test_block_without_id_gets_generated_id():
    xml = '<xml><block type="motor_on"></block></xml>'
    out = xml_to_block_ast(xml)
    assert len(out["roots"]) == 1 and out["roots"][0].startswith("generated_")


def test_extract_workspace_xml_from_dict_and_json_string():
    assert extract_workspace_xml({"project": {"workspace": "<xml/>"}}) == "<xml/>"
    assert extract_workspace_xml({"project": '{"workspace": "<xml/>"}'}) == "<xml/>"


def test_extract_workspace_xml_handles_bad_and_missing():
    assert extract_workspace_xml({"project": "not json"}) == ""
    assert extract_workspace_xml({}) == ""
    assert extract_workspace_xml("not a dict") == ""
    assert extract_workspace_xml({"project": {}}) == ""


def test_extract_workspace_xml_rejects_parsed_non_dict():
    # A project string that parses to valid JSON but isn't an object (a list here)
    # must yield "" rather than crashing on .get().
    assert extract_workspace_xml({"project": "[1, 2, 3]"}) == ""
