"""Stage 1 must preserve developer instructions and record each fallback (#48)."""

import json
from unittest.mock import Mock

import pytest
from google.genai import types

from src.pipeline import prompt_refiner
from src.pipeline.natural_parser import _parse_with_gemini
from src.pipeline.text_pipeline import _review_gemini
from src.utils.dataset import _llm_pick_candidate_value
from src.pipeline.image_pipeline import _save_stage1
from src.utils import gemini_text


@pytest.mark.parametrize(
    ("response", "finish", "expected_status"),
    [
        ("refined text", "STOP", "refined"),
        ("base", "STOP", "refined"),
        ("partial text", "MAX_TOKENS", "fallback_incomplete"),
        ("", "STOP", "fallback_empty"),
        (RuntimeError("400"), None, "fallback_error"),
    ],
)
@pytest.mark.parametrize("model", ["gemini-2.5-flash", "gemini-2.5-flash-lite"])
def test_stage1_gemini_response_and_saved_status(monkeypatch, tmp_path, response, finish, expected_status, model):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("GEMINI_TEXT_MODEL", model)
    constructor = Mock()
    monkeypatch.setattr(gemini_text.genai, "Client", constructor)
    generate = constructor.return_value.models.generate_content
    if isinstance(response, Exception):
        generate.side_effect = response
    else:
        generate.return_value = types.GenerateContentResponse(candidates=[
            types.Candidate(finish_reason=finish, content=types.Content(parts=[types.Part(text=response)]))
        ])
    monkeypatch.setattr(prompt_refiner, "refine_with_openai", lambda *a, **kw: "")
    monkeypatch.setattr(prompt_refiner, "build_dalle_prompt", lambda *a, **kw: "base")
    monkeypatch.setattr(prompt_refiner, "build_gemini_prompt", lambda *a, **kw: {"prompt": "base"})
    monkeypatch.setattr(prompt_refiner, "describe_ambiguous_field_resolutions", lambda *a, **kw: {})
    prompts = prompt_refiner.refine_prompt_dual({}, "humanoid")
    assert constructor.call_args.kwargs["http_options"].api_version == "v1beta"
    config = generate.call_args.kwargs["config"]
    assert config.system_instruction and config.max_output_tokens == 2048
    assert config.thinking_config.thinking_budget == 0
    assert prompts["gemini_refinement"] == expected_status
    assert prompts["gemini"] == (response if expected_status == "refined" else "base")
    _save_stage1(tmp_path, prompts)
    assert json.loads((tmp_path / "stage1_meta.json").read_text("utf-8"))["gemini_refinement"] == expected_status


def test_pipeline_can_skip_gemini_text_without_changing_the_image_prompt(monkeypatch):
    refine = Mock(return_value=("diagnostic prompt", "refined"))
    monkeypatch.setattr(prompt_refiner, "_refine_gemini", refine)
    monkeypatch.setattr(prompt_refiner, "refine_with_openai", lambda *a, **kw: "OpenAI prompt")
    monkeypatch.setattr(prompt_refiner, "build_dalle_prompt", lambda *a, **kw: "DALL-E base")
    monkeypatch.setattr(prompt_refiner, "build_gemini_prompt",
                        lambda *a, **kw: {"prompt": "official image prompt", "reference_local_paths": ["official.png"]})
    monkeypatch.setattr(prompt_refiner, "describe_ambiguous_field_resolutions", lambda *a, **kw: {})
    old = prompt_refiner.refine_prompt_dual({}, "humanoid")
    refine.reset_mock()

    result = prompt_refiner.refine_prompt_dual({}, "humanoid", refine_gemini=False)

    refine.assert_not_called()
    assert result["base_gemini"] == old["base_gemini"]
    assert result["ref_locals"] == old["ref_locals"]
    assert result["openai"] == old["openai"]
    assert result["gemini"] == result["base_gemini"]
    assert result["gemini_refinement"] == "skipped_base_prompt"


def test_other_developer_instructions_reach_the_beta_client(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.delenv("GEMINI_TEXT_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    constructor = Mock()
    monkeypatch.setattr(gemini_text.genai, "Client", constructor)
    generate = constructor.return_value.models.generate_content
    record = {"data": {"Name_JP": "テスト"}}
    generate.return_value.text = "本を読むシーン"
    assert prompt_refiner.generate_random_scene(record, "humanoid") == "本を読むシーン"
    generate.return_value.text = '[{"num":57}]'
    assert _parse_with_gemini("57", "parse") == [{"num": 57}]
    generate.return_value.text = "レビュー済み。"
    assert _review_gemini(record, "原稿。", "scene", "humanoid") == "レビュー済み。"
    generate.return_value.text = '{"value":"A"}'
    assert _llm_pick_candidate_value((("A", "", ""),), "test #48")[:2] == ("A", "llm_gemini")
    assert constructor.call_count == generate.call_count == 4
    assert all(call.kwargs["model"] == "gemini-2.5-flash-lite" for call in generate.call_args_list)
    assert generate.call_args_list[2].kwargs["config"].thinking_config.thinking_budget == 0
    assert all(call.kwargs["http_options"].api_version == "v1beta" for call in constructor.call_args_list)
    assert all(call.kwargs["config"].system_instruction for call in generate.call_args_list)


def test_joint_refinement_is_saved_after_both_characters_are_processed(tmp_path, monkeypatch):
    from src import utils
    from src.gemini import generate
    from src.pipeline import image_pipeline as pipeline

    monkeypatch.setenv("GEMINI_INTER_CHAR_SLEEP", "0")
    monkeypatch.setattr(pipeline, "resolve_target", lambda n, form, work: (n, form, work))
    monkeypatch.setattr(utils, "find_character", lambda n, work: {"data": {"Num": n, "Name_JP": str(n)}})
    monkeypatch.setattr(utils, "apply_generation_gate", lambda *args, **kwargs: (True, {}))
    monkeypatch.setattr(pipeline, "record_num", lambda rec: rec["data"]["Num"])
    monkeypatch.setattr(pipeline, "collect_character_data", lambda *args: {"spec": {"design_reference": {}}})
    outcomes = iter(["refined", "fallback_incomplete"])
    monkeypatch.setattr(pipeline, "refine_prompt_dual",
                        lambda *args, **kwargs: {"base_gemini": "base", "gemini_refinement": next(outcomes)})
    rough = Mock(return_value=[])
    monkeypatch.setattr(generate, "generate_image", rough)
    result = pipeline.run_combined_pipeline(nums=[20, "2-alt"], scene="sofa", out_dir=str(tmp_path))
    assert rough.call_count == 2
    assert result.stage1_prompts["gemini_refinement"] == {"20": "refined", "2-alt": "fallback_incomplete"}


def test_random_scene_asks_openai_before_gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    gemini = Mock(side_effect=AssertionError("OpenAI が答えたら Gemini は呼ばない"))
    monkeypatch.setattr(prompt_refiner, "_random_scene_gemini", gemini)
    monkeypatch.setattr(prompt_refiner, "_random_scene_openai", lambda system, user: "縁側で昼寝するシーン\n補足")
    assert prompt_refiner.generate_random_scene({"data": {"Name_JP": "テスト"}}, "humanoid") == "縁側で昼寝するシーン"

    def refused(system, user):
        raise RuntimeError("rate limited")
    monkeypatch.setattr(prompt_refiner, "_random_scene_openai", refused)
    monkeypatch.setattr(prompt_refiner, "_random_scene_gemini", lambda system, user: "本を読むシーン")
    assert prompt_refiner.generate_random_scene({"data": {"Name_JP": "テスト"}}, "humanoid") == "本を読むシーン"
