# 手工艺学徒工时见证记录操作演示

在新数据库中运行 `python3 -m service --db state/demo.sqlite3 demo`。输出包含逐步的动作名和结构化结果。下表按顺序列出动作与每步预期响应。

| 步骤 | 动作 | 预期响应字段 |
| --- | --- | --- |
| 1 | `grant-dossier` | epoch |
| 2 | `publish-evidence` | revision |
| 3 | `publish-evidence` | revision |
| 4 | `publish-evidence` | revision |
| 5 | `publish-evidence` | HTTP 422 |
| 6 | `calculate-apprentice-credit` | conclusion |
| 7 | `question-hour-portfolio` | turn |
| 8 | `issue-review-receipt` | state |
| 9 | `preview-review-receipt` | answer |
| 10 | `continue-dossier` | turn |
| 11 | `publish-evidence` | revision |
| 12 | `calculate-apprentice-credit` | epoch |
| 13 | `preview-review-receipt` | HTTP 410 |
| 14 | `inspect-pending-reviews` | recheck |
| 15 | `close-access-epoch` | epoch |
| 16 | `calculate-apprentice-credit` | HTTP 403 |
