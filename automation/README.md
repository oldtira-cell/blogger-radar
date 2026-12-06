# 매일 자동 수집 설정 (GitHub Actions)

Pickle의 GitHub 연결 권한으로는 `.github/workflows/` 아래 파일을 푸시할 수 없습니다
(`refusing to allow a GitHub App to create or update workflow ... without workflows permission`).
그래서 워크플로 파일을 여기에 준비해 두었습니다. 아래 둘 중 하나만 하면 매일 자동 수집이 켜집니다.

## 방법 1 — 파일 한 번만 추가 (권장)
1. https://github.com/oldtira-cell/blogger-radar/new/main?filename=.github/workflows/collect.yml 열기
2. 이 폴더의 `collect-workflow.yml` 내용을 그대로 붙여넣기
3. Commit changes

이후 매일 06:00(KST)에 `scripts/collect.py`가 돌고, 데이터가 바뀌면 `github-actions[bot]` 이름으로 자동 커밋됩니다.
바로 한 번 돌려 보려면: Actions 탭 → "파워블로거 레이더 수집" → Run workflow.

## 방법 2 — 권한 허용
Pickle 앱의 GitHub 연결 설정에서 Workflows 쓰기 권한을 켜면, Pickle이 이 파일을
`.github/workflows/collect.yml` 로 직접 커밋할 수 있습니다.
