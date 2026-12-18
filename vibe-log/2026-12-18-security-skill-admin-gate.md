# 任务执行记录

## 任务信息
- **阶段**: 安全事件响应
- **任务编号**: security.1
- **任务名称**: 修复 skill 安装公开 RCE 入口（11 月入侵事件根因）
- **执行日期**: 2026-12-18

## 任务说明

线上服务器（47.86.55.179）于 2026-11-13 起被入侵：攻击者以注册用户身份调用 `POST /skills/install` 写入 `skill.py`，服务端 `importlib` 导入时执行任意代码（root），据此写入 SSH 公钥并植入 Cobalt Strike 后门。本任务封堵该执行链。

## 完成内容
- `/skills/install`、`DELETE /skills/{name}`、`/skills/reload` 三个路由从 `get_current_user` 收紧为 `require_admin`（skill.py 会以服务端身份执行，必须管理员操作）
- `EvalCreateRequest.skill_name` 与 `GET /eval/skills/{skill_name}/sections` 增加 `validate_skill_name` 校验，阻断路径穿越进入 `load_single_skill` 动态导入
- `Settings` 新增 `SECRET_KEY` 字段；`auth/security.py` 在未配置时输出告警（此前 JWT 固定用公开开发密钥，可伪造 `sub=admin` token 直接绕过管理员鉴权）
- 新增 `tests/test_skill_admin_gate.py`（10 例）：普通用户 403、管理员 200、穿越名 400/422、未认证 401

## Commit 记录
- **Commit ID**: `dd43cde`
- **Commit Message**: `fix(security): skill 管理接口仅管理员可用，修复公开 RCE 入口`
- **Branch**: `new-version`
- **Remote**: `origin/new-version`

## 备注
- 测试通过率: 10/10（新增）；既有 `test_eval_api.py` 13/13 未受影响
- 配套运维动作：uvicorn 收回 127.0.0.1 并移交 systemd（安全组 8000 待控制台关闭）、轮换 `.env` 中 `ADMIN_PASSWORD` 并新增 `SECRET_KEY`、清理攻击者注册账号
- 生产 `.env` 必须补 `SECRET_KEY=<强随机值>`，否则 JWT 仍使用公开开发密钥
