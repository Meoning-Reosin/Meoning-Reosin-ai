# 추천 태그

장소 해설(`place_scripts`)을 읽어 추천 축(`axes`)마다 태그와 근거를 뽑고, 사람이 검수한 뒤 DB(`place_axis_tags`)에 넣습니다.

```
extract_tags.py → tags.csv (reviewed: false) → 사람 검수 (reviewed: true) → DB
```

## tags.csv 모양

한 줄 = 장소 하나의 축 하나입니다.

| place_id | place_name | axis | tags | evidence | warnings | reviewed |
| --- | --- | --- | --- | --- | --- | --- |
| 7 | 배재학당 | era | 개화기, 1885년 | 해설에서 그대로 옮긴 문장 | | false |
| 7 | 배재학당 | building | | | | false |
| 1 | 환구단 | religion | 제사 | 제사를 지낸 종교 시설이다. | 근거 문장이 해설에 그대로 없음 | false |

- `tags`: 여러 개면 쉼표로 구분합니다.
- `warnings`: 자동 검사에서 걸린 내용입니다. 검수할 때 먼저 봅니다.

## 검수 규칙

1. `warnings`가 있는 줄을 먼저 보고 `tags`, `evidence`를 고칩니다.
2. 다 본 줄은 `warnings`를 비우고 `reviewed`를 `true`로 바꿉니다.
3. 태그·근거는 항상 이 파일에서만 고칩니다. DB에서 직접 고치지 않습니다.
4. 해설이 바뀌어 다시 뽑으려면 그 장소의 줄을 모두 지우고 다시 실행합니다.
5. 엑셀로 열었다면 **CSV UTF-8** 형식으로 저장합니다. 다른 형식으로 저장하면 한글이 깨집니다.
