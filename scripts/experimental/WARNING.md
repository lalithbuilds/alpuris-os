# ⚠️ Experimental Autonomous Swarm Scripts

These `glm_*.py` scripts are **experimental** research/automation harnesses that:
- Make external LLM API calls (requiring configured API keys in `.env`).
- Execute local repository commands (`shell=False` argument lists).
- Optionally commit/push changes **only when `--push` is explicitly passed** (disabled by default).

Do **not** run these scripts in CI or unattended production environments.
