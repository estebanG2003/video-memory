import youtube


def test_panel_params_known_value():
    # protobuf {1189: {1: id, 3: 1}}, base64; value computed from the
    # Linux script that was tested on 2026-11-09
    assert youtube.panel_params("jNQXAC9IVRw") == "qgkPCgtqTlFYQUM5SVZSdxgB"


def test_segments_walks_nested_view_models():
    data = {"a": [{"transcriptSegmentViewModel": {"simpleText": " Hello "}},
                  {"b": {"transcriptSegmentViewModel": {"runs": [{"text": "wor"}, {"text": "ld"}]}}},
                  {"transcriptSegmentViewModel": {"simpleText": "  "}}]}
    assert youtube.segments(data, "transcriptSegmentViewModel") == ["Hello", "world"]


def test_to_prose_collapses_whitespace():
    assert youtube.to_prose(["a\nb", "  c  "]) == "a b c"
