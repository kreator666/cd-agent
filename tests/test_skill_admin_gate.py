"""Skill 管理接口管理员鉴权与 eval 动态加载名校验测试。

安全背景：/skills/install 会把 skill.py 写入 skills/ 目录并立即 import 执行，
历史上任何注册用户都可调用（线上已被用于植入后门）。现在这些接口仅管理员可用，
且 eval 动态加载的 skill_name 禁止路径穿越。
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from comedy_agent.api.routers.eval import EvalCreateRequest
from comedy_agent.api.server import app, state
from comedy_agent.core.config import settings


def _patched_create_engine(*args, **kwargs):
    from sqlalchemy import StaticPool, create_engine

    kwargs["poolclass"] = StaticPool
    kwargs.setdefault("connect_args", {})
    kwargs["connect_args"]["check_same_thread"] = False
    return create_engine(*args, **kwargs)


@pytest.fixture
def client():
    with patch(
        "comedy_agent.memory.medium_term.create_engine", side_effect=_patched_create_engine
    ), patch("comedy_agent.api.server.AgentOrchestrator") as mock_orch_cls:
        mock_orch = MagicMock()
        mock_orch.run.return_value = {"output": "mocked", "messages": []}
        mock_orch_cls.return_value = mock_orch

        from comedy_agent.memory.medium_term import SQLMemoryStore
        store = SQLMemoryStore(db_url="sqlite:///:memory:")
        state.memory = store
        state.orch = mock_orch

        store.get_or_create_user("test_user", "测试用户")
        store.get_token_account("test_user")

        with TestClient(app) as c:
            yield c

        state.memory = None
        state.orch = None


def _headers(user_id: str) -> dict[str, str]:
    from comedy_agent.auth.security import create_access_token

    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


_INSTALL_PAYLOAD = {
    "name": "some_skill",
    "skill_md": "# 某技能\n\n## 描述\n\n测试用\n",
    "prompt_txt": "写个段子",
    "skill_py": "class Skill:\n    pass\n",
}


class TestSkillAdminGate:
    """普通用户不得安装/卸载/重载 Skill（skill.py 会以服务端身份执行）。"""

    def test_install_forbidden_for_normal_user(self, client):
        res = client.post(
            "/skills/install", json=_INSTALL_PAYLOAD, headers=_headers("test_user")
        )
        assert res.status_code == 403, res.text

    def test_uninstall_forbidden_for_normal_user(self, client):
        res = client.delete("/skills/some_skill", headers=_headers("test_user"))
        assert res.status_code == 403, res.text

    def test_reload_forbidden_for_normal_user(self, client):
        res = client.post("/skills/reload", headers=_headers("test_user"))
        assert res.status_code == 403, res.text

    def test_install_allowed_for_admin(self, client, tmp_path):
        mock_skill = MagicMock()
        with patch.object(settings, "skills_dir", tmp_path), patch(
            "comedy_agent.skills.loader.load_single_skill", return_value=mock_skill
        ):
            res = client.post(
                "/skills/install", json=_INSTALL_PAYLOAD, headers=_headers(settings.admin_user_id)
            )
        assert res.status_code == 200, res.text
        assert (tmp_path / "some_skill" / "skill.py").exists()
        assert (tmp_path / "some_skill" / "SKILL.md").exists()
        state.orch.register_skill.assert_called_with(mock_skill)

    def test_install_rejects_traversal_name(self, client):
        payload = dict(_INSTALL_PAYLOAD, name="../evil")
        res = client.post(
            "/skills/install", json=payload, headers=_headers(settings.admin_user_id)
        )
        assert res.status_code == 400, res.text

    def test_unauthenticated_install_rejected(self, client):
        res = client.post("/skills/install", json=_INSTALL_PAYLOAD)
        assert res.status_code == 401, res.text


class TestEvalSkillNameValidation:
    """eval 动态加载的 skill_name 只允许字母/数字/下划线/连字符。"""

    def test_model_rejects_traversal(self):
        with pytest.raises(ValidationError):
            EvalCreateRequest(
                skill_name="../../tmp/evil",
                topic="话题",
                attitude="态度",
                bias="无",
                emotion="情绪",
            )

    def test_model_rejects_path_separator(self):
        with pytest.raises(ValidationError):
            EvalCreateRequest(
                skill_name="a/b",
                topic="话题",
                attitude="态度",
                bias="无",
                emotion="情绪",
            )

    def test_session_create_rejects_traversal(self, client):
        res = client.post(
            "/eval/sessions",
            json={
                "skill_name": "../evil",
                "topic": "话题",
                "attitude": "态度",
                "bias": "无",
                "emotion": "情绪",
            },
            headers=_headers("test_user"),
        )
        assert res.status_code == 422, res.text

    def test_sections_rejects_invalid_name(self, client):
        res = client.get("/eval/skills/a.b/sections", headers=_headers("test_user"))
        assert res.status_code == 400, res.text
