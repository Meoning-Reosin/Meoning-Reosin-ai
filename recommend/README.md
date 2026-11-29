# 추천 태그

장소 해설(`place_scripts`)을 읽어 추천 축(`axes`)마다 태그와 근거를 뽑고, 사람이 검수한 뒤 DB(`place_axis_tags`)에 넣습니다.

```
extract_tags.py → tags/{place_id}.json (reviewed: false) → 사람 검수 (reviewed: true) → DB
```

## 태그 파일 모양

```json
{
  "place_id": 7,
  "reviewed": false,
  "warnings": ["religion: 근거 문장이 해설에 그대로 없음 (지어냈는지 확인)"],
  "axes": {
    "era": {"tags": ["개화기"], "evidence": "해설에서 그대로 옮긴 문장"},
    "building": {"tags": [], "evidence": ""},
    "religion": {"tags": ["감리교 선교"], "evidence": "해설에서 그대로 옮긴 문장"}
  }
}
```

## 검수 규칙

1. `warnings`를 먼저 보고 해당 축의 `tags`, `evidence`를 고칩니다.
2. 다 봤으면 `warnings`를 `[]`로 비우고 `reviewed`를 `true`로 바꿉니다.
3. 태그·근거는 항상 파일에서만 고칩니다. DB에서 직접 고치지 않습니다.
4. 해설이 바뀌어 다시 뽑으려면 그 장소의 파일을 지우고 다시 실행합니다.
