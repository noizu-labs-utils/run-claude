"""Tests for run_claude.profiles inspection helpers."""

import re

import pytest

from run_claude.profiles import (
    clear_caches,
    format_profile_list,
    format_profile_view,
    inspect_profile,
    list_profile_infos,
    list_profiles,
)


def test_list_profile_infos_includes_display_names():
    infos = {info.name: info for info in list_profile_infos()}
    assert "alibaba" in infos
    assert infos["alibaba"].display_name == "Alibaba Token Plan"
    assert infos["alibaba"].source_path.exists()


def test_list_profiles_matches_infos():
    assert list_profiles() == [info.name for info in list_profile_infos()]


def test_inspect_alibaba_tiers_and_extended(monkeypatch, tmp_path):
    # Hermetic: pin resolution to the built-in catalog (see test_inspect_wafer_tiers).
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    try:
        _assert_alibaba_inspection()
    finally:
        clear_caches()


def _assert_alibaba_inspection():
    inspection = inspect_profile("alibaba")
    assert inspection is not None
    assert inspection.name == "alibaba"
    assert inspection.display_name == "Alibaba Token Plan"
    assert inspection.fable_fallback is False

    opus = inspection.tiers["opus"]
    assert opus.model_name == "alibaba/qwen3.8-max"
    assert opus.internal_name == "anthropic/qwen3.8-max"
    assert opus.key_env == "QWEN_SUB_KEY"
    assert opus.instance == "qwen"
    assert "token-plan.ap-southeast-1.maas.aliyuncs.com" in opus.api_base

    fable = inspection.tiers["fable"]
    assert fable.model_name == "alibaba/deepseek-v4-pro-0813"
    assert fable.internal_name == "anthropic/deepseek-v4-pro-0813"

    sonnet = inspection.tiers["sonnet"]
    assert sonnet.internal_name == "anthropic/glm-5.2"

    haiku = inspection.tiers["haiku"]
    assert haiku.internal_name == "anthropic/qwen3.6-flash"

    extra_names = {item.model_name for item in inspection.extended}
    assert "alibaba/kimi-k2.7-code" in extra_names
    assert "alibaba/deepseek-v4-pro" in extra_names
    assert "alibaba/minimax-m2.5" in extra_names
    # Tier models themselves are not repeated as additional models.
    assert "alibaba/qwen3.8-max" not in extra_names


def test_inspect_wafer_tiers(monkeypatch, tmp_path):
    # Hermetic: pin resolution to the built-in catalog. inspect_profile merges
    # ~/.config/run-claude/models.yaml over built-ins, so a host with stale
    # user overrides would otherwise fail this repo-tier assertion.
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    try:
        _assert_wafer_inspection()
    finally:
        clear_caches()


def _assert_wafer_inspection():
    inspection = inspect_profile("wafer")
    assert inspection is not None
    assert inspection.name == "wafer"
    assert inspection.display_name == "Wafer Serverless"

    fable = inspection.tiers["fable"]
    assert fable.model_name == "wafer/kimi-k3[1m]"
    assert fable.internal_name == "anthropic/Kimi-K3"
    assert fable.key_env == "WAFER_AI_API_KEY"
    assert "pass.wafer.ai" in fable.api_base

    # Tier remap (2026-10): opus=Qwen3.8-27B, sonnet=GLM-5.3-Flash, haiku=DS-V4.1-Flash-1017
    expected_internal = {
        "opus": "anthropic/Qwen3.8-27B",
        "sonnet": "anthropic/GLM-5.3-Flash",
        "haiku": "anthropic/DeepSeek-V4.1-Flash-1017",
    }
    for tier, internal in expected_internal.items():
        binding = inspection.tiers[tier]
        assert binding.internal_name == internal
        assert binding.key_env == "WAFER_AI_API_KEY"
        assert "pass.wafer.ai" in binding.api_base

    extra_names = {item.model_name for item in inspection.extended}
    assert "wafer/deepseek-v4-flash-0731-fast[1m]" in extra_names
    assert "wafer/glm-5.2[1m]" in extra_names


def test_inspect_zai_pro_instances(monkeypatch, tmp_path):
    # Hermetic: pin resolution to the built-in catalog (see test_inspect_wafer_tiers).
    # A host with a stale ~/.config/run-claude/user.profiles.yaml zai-pro override
    # would otherwise shadow this repo's haiku_model update.
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    try:
        inspection = inspect_profile("zai-pro")
        assert inspection is not None
        assert inspection.tiers["fable"].internal_name == "anthropic/glm-5.4"
        # Effort ladder (2026-10): fable = glm-5.3 at max; opus = glm-5.3-flash at
        # max, sonnet at high (FlashX is not subscribed); haiku = flash at low.
        assert inspection.tiers["fable"].model_name == "zai/glm-5.4 (sub, max)"
        assert inspection.tiers["opus"].model_name == "zai/glm-5.3-flash (sub, max)"
        assert inspection.tiers["opus"].internal_name == "anthropic/glm-5.3-flash"
        assert inspection.tiers["opus"].key_env == "ZAI_SUB_KEY"
        assert inspection.tiers["opus"].instance == "zai"
        assert inspection.tiers["haiku"].model_name == "zai/glm-5.3-flash (sub, low)"
        assert inspection.tiers["haiku"].internal_name == "anthropic/glm-5.3-flash"

        tyna = next(item for item in inspection.extended if item.model_name == "zai-alt/glm-5.3-flash")
        assert tyna.key_env == "ZAI_SUB_KEY_TYNA"
        assert tyna.instance == "tyna"
        assert tyna.internal_name == "anthropic/glm-5.3-flash"
    finally:
        clear_caches()


def test_inspect_zai_pro_alt_defaults_to_tyna(monkeypatch, tmp_path):
    # Hermetic: see test_inspect_zai_pro_instances.
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    try:
        inspection = inspect_profile("zai-pro-alt")
        assert inspection is not None
        assert inspection.display_name == "Zai Subscription (Alt)"
        assert inspection.tiers["opus"].model_name == "zai-alt/glm-5.3-flash (sub, max)"
        # Effort ladder (2026-10): mirrors zai-pro — sonnet = flash at high.
        assert inspection.tiers["sonnet"].model_name == "zai-alt/glm-5.3-flash (sub, high)"
        assert inspection.tiers["haiku"].model_name == "zai-alt/glm-5.3-flash (sub, low)"
        assert inspection.tiers["fable"].model_name == "zai-alt/glm-5.4 (sub, max)"
        assert inspection.tiers["opus"].internal_name == "anthropic/glm-5.3-flash"
        assert inspection.tiers["sonnet"].internal_name == "anthropic/glm-5.3-flash"
        assert inspection.tiers["haiku"].internal_name == "anthropic/glm-5.3-flash"
        assert inspection.tiers["fable"].internal_name == "anthropic/glm-5.4"
        assert inspection.tiers["opus"].key_env == "ZAI_SUB_KEY_TYNA"
        assert inspection.tiers["opus"].instance == "tyna"

        extra_names = {item.model_name for item in inspection.extended}
        assert "zai-alt/glm-5.3-flash[1m]" in extra_names
        assert "zai-alt/glm-5.4[1m]" in extra_names
        assert "zai-oa-alt/glm-5.4" in extra_names
        assert "zai-alt/glm-5.4 (sub, low)" in extra_names
        # glm-5.4 replaced the non-flash glm-5.3 ids (2026-12-07)
        assert not any(
            re.search(r"/glm-5\.3(?!-flash)", name) for name in extra_names
        )
        assert "zai-alt/opus" not in extra_names
        assert "zai/opus" not in extra_names
    finally:
        clear_caches()


def test_zai_alt_profile_is_alias_of_zai_pro_alt():
    alt = inspect_profile("zai-alt")
    pro_alt = inspect_profile("zai-pro-alt")
    assert alt is not None and pro_alt is not None
    assert alt.tiers["opus"].model_name == pro_alt.tiers["opus"].model_name
    assert alt.tiers["opus"].key_env == "ZAI_SUB_KEY_TYNA"


def test_zai_alt_catalog_clone_mirrors_zai_skus():
    from run_claude.profiles import load_model_definitions

    models = load_model_definitions(force_reload=True, quiet=True)
    assert "zai-alt/glm-5.3-flash" in models
    src = models["zai/glm-5.3-flash"]
    dst = models["zai-alt/glm-5.3-flash"]
    assert dst.litellm_params["model"] == src.litellm_params["model"]
    assert dst.litellm_params["api_base"] == src.litellm_params["api_base"]
    assert src.litellm_params["api_key"] == "os.environ/ZAI_SUB_KEY"
    assert dst.litellm_params["api_key"] == "os.environ/ZAI_SUB_KEY_TYNA"
    assert "zai-alt/glm-5.3-flash[1m]" in models
    assert "zai-oa-alt/glm-5.3" in models
    assert models["zai-oa-alt/glm-5.3"].litellm_params["model"] == (
        models["zai-oa/glm-5.3"].litellm_params["model"]
    )


def test_inspect_cerebras_explicit_fable_tier(monkeypatch, tmp_path):
    # Hermetic: see test_inspect_zai_pro_instances. Without this a host
    # ~/.config/run-claude/models.yaml masked the missing catalog entry.
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    try:
        inspection = inspect_profile("cerebras")
        assert inspection is not None
        assert inspection.fable_fallback is False
        assert inspection.tiers["fable"].model_name == "cerebras/zai-glm-4.7"
        # Tier variance (2026-10): gemma-4-31b dropped from the catalog;
        # opus = qwen-3.8-27b, haiku = llama-3.3-70b (was gpt-oss-120b, dup of sonnet).
        assert inspection.tiers["opus"].model_name == "cerebras/qwen-3.8-27b"
        assert inspection.tiers["sonnet"].model_name == "cerebras/gpt-oss-120b"
        assert inspection.tiers["haiku"].model_name == "cerebras/llama-3.3-70b"
        assert inspection.tiers["opus"].key_env == "CEREBRAS_API_KEY"
    finally:
        clear_caches()


def test_inspect_missing_returns_none():
    assert inspect_profile("definitely-not-a-profile") is None


def test_unprefixed_models_group_by_named_key():
    inspection = inspect_profile("anthropic")
    assert inspection is not None
    families = {ks.family for ks in inspection.key_sets}
    assert "anthropic" in families
    assert not any(name.startswith("claude-") for name in families)


def test_format_profile_view_headers():
    inspection = inspect_profile("alibaba")
    text = format_profile_view(inspection)
    assert "ROLE" in text
    assert "MODEL NAME" in text
    assert "INTERNAL NAME" in text
    assert "KEY ENV" in text
    assert "INSTANCE" in text
    assert "Additional models:" in text
    assert "Key sets:" in text
    assert "FAMILY" in text
    assert "DEFAULT ENV" in text
    assert "OVERRIDE" in text
    assert "QWEN_SUB_KEY" in text


def test_inspect_zai_pro_key_sets(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    # Hermetic: ignore any real ~/.config/run-claude overrides so key-set
    # families reflect the repo profiles only (CI has no user config).
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    inspection = inspect_profile("zai-pro")
    assert inspection is not None
    families = {ks.family: ks for ks in inspection.key_sets}
    assert "zai" in families
    assert families["zai"].key_env == "ZAI_SUB_KEY"
    assert families["zai"].instance == "zai"
    assert families["zai"].override == ""
    # zai-tyna tier aliases were removed (its SKUs live under zai-alt clones);
    # zai-pro binds zai/* slots plus zai-alt/zai-oa SKUs via its extended list.
    assert "zai-tyna" not in families
    clear_caches()


def test_inspect_zai_pro_alt_key_sets(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    # Hermetic: ignore any real ~/.config/run-claude overrides so key-set
    # families reflect the repo profiles only (CI has no user config).
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )
    clear_caches()
    inspection = inspect_profile("zai-pro-alt")
    assert inspection is not None
    families = {ks.family: ks for ks in inspection.key_sets}
    assert "zai-alt" in families
    assert families["zai-alt"].key_env == "ZAI_SUB_KEY_TYNA"
    assert families["zai-alt"].instance == "tyna"
    # Tiers stay keyed to the tyna key, but the extended list also carries bare
    # zai/*, zai-oa/*, alibaba, groq and cerebras SKUs (2026-10 breadth), so the
    # zai family (ZAI_SUB_KEY) is reported alongside it.
    assert "zai" in families
    assert families["zai"].key_env == "ZAI_SUB_KEY"
    assert families["zai"].instance == "zai"
    clear_caches()


def test_inspect_key_set_family_override(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    from run_claude.state import State, save_state

    save_state(State(key_families={"zai": "tyna"}))
    inspection = inspect_profile("zai-pro")
    assert inspection is not None
    zai = next(ks for ks in inspection.key_sets if ks.family == "zai")
    assert zai.override == "tyna"
    assert zai.override_env == "ZAI_SUB_KEY_TYNA"
    assert zai.effective_instance == "tyna"
    assert zai.effective_env == "ZAI_SUB_KEY_TYNA"
    text = format_profile_view(inspection)
    assert "tyna" in text
    assert "OVERRIDE" in text


def test_list_profile_infos_with_keys_includes_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    from run_claude.state import State, save_state

    save_state(State(key_families={"zai-alt": "zai"}))
    infos = {info.name: info for info in list_profile_infos(with_keys=True)}
    assert "zai-pro-alt" in infos
    brief = " ".join(ks.brief() for ks in infos["zai-pro-alt"].key_sets)
    assert "zai-alt=" in brief
    assert "->zai" in brief
    listing = format_profile_list(list(infos.values()))
    assert "zai-pro-alt" in listing
    assert "alibaba" in listing
    assert "QWEN_SUB_KEY" in listing


def _assert_no_flashx_refs(profile_name):
    """No profile may reference glm-5.3-flashx: FlashX is not in the z.ai subscription.

    The glm-5.3-flashx model cards stay in models.yaml (the SKUs exist), but
    profiles must bind the plain glm-5.3-flash equivalents instead. Checks tier
    slots as well as the extended list.
    """
    from run_claude.profiles import load_profile

    profile = load_profile(profile_name)
    assert profile is not None
    meta = profile.meta
    names = list(meta.extended or [])
    for slot in ("opus_model", "sonnet_model", "haiku_model", "fable_model"):
        value = getattr(meta, slot, None)
        if value:
            names.append(value)
    for name in names:
        assert "flashx" not in name, f"flashx is not subscribed: {name!r}"


def test_zai_pro_x_profile_exists_without_flashx():
    # The -x profiles are kept for compatibility but no longer bind FlashX.
    #
    # The display name no longer claims FlashX (it is not in the subscription),
    # but the profile key zai-pro-x is kept so existing aliases and saved
    # bindings keep resolving. zai-pro-x is now equivalent to zai-pro. The
    # contract that matters -- no flashx bindings anywhere -- is enforced by
    # _assert_no_flashx_refs below.
    assert "zai-pro-x" in list_profiles()
    inspection = inspect_profile("zai-pro-x")
    assert inspection is not None
    assert inspection.name == "zai-pro-x"
    assert inspection.display_name == "Zai Subscription (legacy -x alias)"
    assert inspection.tiers["opus"].internal_name == "anthropic/glm-5.3-flash"
    assert inspection.tiers["sonnet"].internal_name == "anthropic/glm-5.3-flash"
    assert inspection.tiers["opus"].instance == "zai"

    extra_names = {item.model_name for item in inspection.extended}
    assert "zai/glm-5.3-flash" in extra_names
    assert "zai/glm-5.3-flash[1m]" in extra_names

    _assert_no_flashx_refs("zai-pro-x")


def test_zai_alt_x_profile_exists_without_flashx():
    assert "zai-alt-x" in list_profiles()
    inspection = inspect_profile("zai-alt-x")
    assert inspection is not None
    assert inspection.name == "zai-alt-x"
    assert inspection.display_name == "Zai Subscription (Alt, legacy -x alias)"
    assert inspection.tiers["opus"].model_name == "zai-alt/glm-5.3-flash"
    assert inspection.tiers["sonnet"].model_name == "zai-alt/glm-5.3-flash"
    assert inspection.tiers["opus"].internal_name == "anthropic/glm-5.3-flash"
    assert inspection.tiers["haiku"].model_name == "zai-alt/glm-5.3-flash"
    assert inspection.tiers["fable"].model_name == "zai-alt/glm-5.4"

    extra_names = {item.model_name for item in inspection.extended}
    assert "zai-alt/glm-5.3-flash[1m]" in extra_names
    assert "zai-oa-alt/glm-5.3-flash" in extra_names

    _assert_no_flashx_refs("zai-alt-x")


def test_zai4_profiles_mirror_siblings_on_glm_5_4(monkeypatch, tmp_path):
    # INFRAS-040: zai4-pro / zai4-alt bind opus, sonnet and fable to glm-5.4;
    # haiku stays on glm-5.3-flash (there is no 5.4 flash). The enabled lists
    # are shared with the sibling profiles via YAML anchors.
    _pin_builtin_profile_resolution(monkeypatch, tmp_path)
    clear_caches()
    try:
        assert "zai4-pro" in list_profiles()
        assert "zai4-alt" in list_profiles()

        pro = inspect_profile("zai4-pro")
        alt = inspect_profile("zai4-alt")
        assert pro is not None and alt is not None
        assert pro.display_name == "Zai Subscription (GLM 5.4)"
        assert alt.display_name == "Zai Subscription (Alt, GLM 5.4)"

        assert pro.tiers["opus"].model_name == "zai/glm-5.4 (sub, max)"
        assert pro.tiers["sonnet"].model_name == "zai/glm-5.4 (sub, high)"
        assert pro.tiers["haiku"].model_name == "zai/glm-5.3-flash (sub, low)"
        assert pro.tiers["fable"].model_name == "zai/glm-5.4 (sub, max)"

        assert alt.tiers["opus"].model_name == "zai-alt/glm-5.4 (sub, max)"
        assert alt.tiers["sonnet"].model_name == "zai-alt/glm-5.4 (sub, high)"
        assert alt.tiers["haiku"].model_name == "zai-alt/glm-5.3-flash (sub, low)"
        assert alt.tiers["fable"].model_name == "zai-alt/glm-5.4 (sub, max)"

        sibling_pro = inspect_profile("zai-pro")
        sibling_alt = inspect_profile("zai-alt")
        assert sibling_pro is not None and sibling_alt is not None

        # inspect_profile subtracts each profile's own tier ids from its
        # extended view, so sibling equality is asserted on the raw YAML
        # lists (load_profile) and on tiers ∪ extended.
        from run_claude.profiles import load_profile

        slots = ("opus", "sonnet", "haiku", "fable")
        assert sorted(load_profile("zai4-pro").meta.extended) == sorted(
            load_profile("zai-pro").meta.extended
        )
        assert sorted(load_profile("zai4-alt").meta.extended) == sorted(
            load_profile("zai-alt").meta.extended
        )

        pro_enabled = {item.model_name for item in pro.extended} | {pro.tiers[t].model_name for t in slots}
        alt_enabled = {item.model_name for item in alt.extended} | {alt.tiers[t].model_name for t in slots}
        sibling_pro_enabled = (
            {item.model_name for item in sibling_pro.extended}
            | {sibling_pro.tiers[t].model_name for t in slots}
        )
        sibling_alt_enabled = (
            {item.model_name for item in sibling_alt.extended}
            | {sibling_alt.tiers[t].model_name for t in slots}
        )
        assert pro_enabled == sibling_pro_enabled
        assert alt_enabled == sibling_alt_enabled

        # Every tier id of each profile is enabled in its profile's list.
        for tier in slots:
            assert pro.tiers[tier].model_name in pro_enabled
            assert alt.tiers[tier].model_name in alt_enabled
    finally:
        clear_caches()


def _pin_builtin_profile_resolution(monkeypatch, tmp_path):
    """Hermetic: pin resolution to the built-in catalog (see test_inspect_wafer_tiers)."""
    monkeypatch.setattr(
        "run_claude.profiles.get_user_models_file",
        lambda: tmp_path / "no-user-models.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_file",
        lambda: tmp_path / "no-user-profiles.yaml",
    )
    monkeypatch.setattr(
        "run_claude.profiles.get_user_profiles_override_file",
        lambda: tmp_path / "no-user-profile-override.yaml",
    )


def test_profile_meta_env_passthrough_defaults_false():
    from run_claude.profiles import ProfileMeta

    assert ProfileMeta.from_dict({}).env_passthrough is False
    assert ProfileMeta.from_dict({"name": "x"}).env_passthrough is False


def test_profile_meta_env_passthrough_coercion_matrix():
    """Quoted "false" must not enable passthrough; unrecognised values stay False."""
    from run_claude.profiles import ProfileMeta

    def parse(value):
        return ProfileMeta.from_dict({"env_passthrough": value}).env_passthrough

    # Real booleans
    assert parse(True) is True
    assert parse(False) is False
    # Strings, both cases (the quoted-"false" footgun from review)
    assert parse("true") is True
    assert parse("false") is False
    assert parse("TRUE") is True
    assert parse("False") is False
    assert parse("yes") is True
    assert parse("off") is False
    assert parse("") is False
    # Null / absent
    assert parse(None) is False
    # Numeric YAML scalars
    assert parse(1) is True
    assert parse(0) is False
    # Unrecognised -> default False, never a raise (hot path on every command)
    assert parse("maybe") is False
    assert parse("2") is False


def test_profile_to_dict_round_trips_env_passthrough():
    from run_claude.profiles import Profile, ProfileMeta

    profile = Profile(meta=ProfileMeta(name="t", env_passthrough=True))
    assert profile.to_dict()["meta"]["env_passthrough"] is True
    restored = Profile.from_dict(profile.to_dict())
    assert restored.meta.env_passthrough is True


def test_anthropic_profile_pins_claude_slots(monkeypatch, tmp_path):
    from run_claude.profiles import load_profile

    _pin_builtin_profile_resolution(monkeypatch, tmp_path)
    clear_caches()
    try:
        profile = load_profile("anthropic")
        assert profile is not None
        # 2026-11-11: pinned so the /model picker follows the profile (CLI table lagged).
        assert profile.meta.env_passthrough is False
        assert profile.meta.fable_model == "claude-fable-5-2"
    finally:
        clear_caches()


def test_env_passthrough_stays_off_otherwise(monkeypatch, tmp_path):
    from run_claude.profiles import load_profile

    _pin_builtin_profile_resolution(monkeypatch, tmp_path)
    clear_caches()
    try:
        for name in ("cerebras", "alibaba", "zai-pro", "wafer", "claude-plan"):
            profile = load_profile(name)
            assert profile is not None
            assert profile.meta.env_passthrough is False, name
    finally:
        clear_caches()


def test_profile_meta_from_data_env_passthrough_flat_and_nested():
    from run_claude.profiles import _profile_meta_from_data

    flat = _profile_meta_from_data("t", {"env_passthrough": True})
    nested = _profile_meta_from_data("t", {"meta": {"env_passthrough": True}})
    assert flat.env_passthrough is True
    assert nested.env_passthrough is True


def test_local_profile_offers_dory_optin_not_slot(monkeypatch, tmp_path):
    from run_claude.profiles import load_model_definitions, load_profile

    _pin_builtin_profile_resolution(monkeypatch, tmp_path)
    clear_caches()
    try:
        # Renamed local -> local-ollama on 2026-12-15 (local is now the
        # anthropic copy with self-hosted sonnet/haiku).
        profile = load_profile("local-ollama")
        assert profile is not None
        # 2026-11-11 (#80 follow-up): dory stays opt-in on the extended list —
        # haiku keeps localhost local-small (user decision; slot mapping reverted).
        assert profile.meta.haiku_model == "local-small"
        assert profile.meta.opus_model == "local-large"
        assert profile.meta.sonnet_model == "local-medium"
        assert "dory" in profile.meta.extended
        models = load_model_definitions(force_reload=True, quiet=True)
        entry = models["dory"]
        assert entry.litellm_params["model"] == "openai/dory"
        assert entry.litellm_params["api_base"] == "https://inference.noizu.com/v1"
        # Credentials by reference only — dc `auto litellm_master_key` exports as
        # LITELLM_API_KEY; CF Access service token via CF_LITELLM_CLIENT_ID/SECRET.
        # Values must never be inlined into the catalog.
        assert entry.litellm_params["api_key"] == "os.environ/LITELLM_API_KEY"
        headers = entry.litellm_params["extra_headers"]
        assert headers["CF-Access-Client-Id"] == "os.environ/CF_LITELLM_CLIENT_ID"
        assert headers["CF-Access-Client-Secret"] == "os.environ/CF_LITELLM_CLIENT_SECRET"
    finally:
        clear_caches()


def test_hydrate_expands_nested_extra_headers(monkeypatch):
    from run_claude.profiles import ModelDef, hydrate_model_def

    monkeypatch.setenv("CF_LITELLM_CLIENT_ID", "test-client-id.access")
    monkeypatch.setenv("CF_LITELLM_CLIENT_SECRET", "test-client-secret")
    monkeypatch.delenv("CF_LITELLM_UNSET", raising=False)
    defn = ModelDef(
        model_name="dory",
        litellm_params={
            "extra_headers": {
                "CF-Access-Client-Id": "os.environ/CF_LITELLM_CLIENT_ID",
                "CF-Access-Client-Secret": "os.environ/CF_LITELLM_CLIENT_SECRET",
                "X-Static": "passthrough",
            },
            "api_key": "os.environ/CF_LITELLM_UNSET",
            "drop_params": True,
        },
    )
    out = hydrate_model_def(defn)
    headers = out.litellm_params["extra_headers"]
    assert headers["CF-Access-Client-Id"] == "test-client-id.access"
    assert headers["CF-Access-Client-Secret"] == "test-client-secret"
    assert headers["X-Static"] == "passthrough"
    # Unset vars keep the placeholder (existing convention).
    assert out.litellm_params["api_key"] == "os.environ/CF_LITELLM_UNSET"
    assert out.litellm_params["drop_params"] is True


def test_local_profile_is_anthropic_copy_with_selfhosted_sonnet_haiku(monkeypatch, tmp_path):
    from run_claude.profiles import load_model_definitions, load_profile

    _pin_builtin_profile_resolution(monkeypatch, tmp_path)
    clear_caches()
    try:
        local = load_profile("local")
        anthropic = load_profile("anthropic")
        assert local is not None and anthropic is not None
        # 2026-12-15: sonnet/haiku on the tunneled self-hosted models.
        assert local.meta.sonnet_model == "strata/qwen3.8-flash"
        assert local.meta.haiku_model == "zeno/socrates-1"
        assert local.meta.opus_model == anthropic.meta.opus_model
        assert local.meta.fable_model == anthropic.meta.fable_model
        # Extended list shared with anthropic via the YAML anchor.
        assert list(local.meta.extended) == list(anthropic.meta.extended)
        models = load_model_definitions(force_reload=True, quiet=True)
        for name, port in (("strata/qwen3.8-flash", 8080), ("zeno/socrates-1", 11435)):
            params = models[name].litellm_params
            assert params["api_base"] == f"http://localhost:{port}/v1"
            # Key by reference only, never inlined.
            assert params["api_key"] == "os.environ/STRATA_API_KEY"
    finally:
        clear_caches()
