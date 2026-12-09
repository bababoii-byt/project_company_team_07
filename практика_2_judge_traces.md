# Практика 2. Судья трасс

## Разметка

Независимо размечаем одни и те же 20 дней по [листу разметки](labels/p2_judge/blind_review.md) и сохраняют копии шаблона как `annotator_a.jsonl` и `annotator_b.jsonl`. После расчёта согласия записываем для каждого расхождения день, обе метки, шаги и согласованную оценку. #TODO Зафиксировать эталон до просмотра ответов судьи в `calibration_gold.jsonl` и `holdout_gold.jsonl`.

| Набор | Сценарии | Дней |
|---|---|---:|
| Калибровка | `v3_dev_01`, `v3_dev_02` | 10 |
| Отложенная проверка | `v3_dev_03` | 10 |
| Поправка Рогана–Гладена | `v3_dev_04` | 10 |

```bash
d=labels/p2_judge
cat "$d/calibration.jsonl" "$d/holdout.jsonl" > "$d/labeling_traces.jsonl"
python tools/judge_traces.py "$d/labeling_traces.jsonl" \
  --agreement "$d/annotator_a.jsonl" "$d/annotator_b.jsonl" > "$d/agreement.json"
```

## Запуск судьи

```bash
d=labels/p2_judge
python tools/judge_traces.py "$d/calibration.jsonl" \
  --calibration "$d/calibration_gold.jsonl" --rubric v0 --live \
  --save-recorded "$d/v0_calibration_raw" --json > "$d/v0_calibration.json"
```

```bash
for rubric in v0 v1; do
  python tools/judge_traces.py "$d/holdout.jsonl" --rubric "$rubric" --live \
    --calibration-run "$d/calibration.jsonl" --calibration "$d/calibration_gold.jsonl" \
    --target-labels "$d/holdout_gold.jsonl" \
    --save-recorded "$d/${rubric}_holdout_raw" --json > "$d/${rubric}_holdout.json"
done
python tools/judge_traces.py "$d/target.jsonl" --rubric v1 --live \
  --calibration-run "$d/calibration.jsonl" --calibration "$d/calibration_gold.jsonl" \
  --calibration-recorded "$d/v1_holdout_raw/calibration.jsonl" \
  --save-recorded "$d/v1_target_raw" --json > p2_judge.json
```

