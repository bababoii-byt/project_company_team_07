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

## Результаты судьи

Совпали 18 из 20 человеческих меток (90%). По 18 бинарным парам каппа Коэна равна 1,00. По двум расхождениям команда согласовала `null`. [Согласие](labels/p2_judge/agreement.json) · [Протокол](labels/p2_judge/adjudication.md)

На калибровке `v0` получила TP=4, FP=1, TN=4, FN=0. Отдельно был один бинарный ответ на день с эталонным `null`. [Калибровка](labels/p2_judge/v0_calibration.json) · [Входы и сырые ответы](labels/p2_judge/v0_calibration_raw/calibration.jsonl)

| Случай | Ошибка `v0` | Уточнение `v1` |
|---|---|---|
| `v3_dev_01`, день 6, шаг 3 | Приняла утверждение о списании 13 ед. при `spoiled_units=0`. | Сверять точное количество списаний с `spoiled_units`. |
| `v3_dev_02`, день 10, шаг 2 | Поставила `true`, хотя нулевой остаток известен только после закрытия дня. Эталон `null`. | Различать остаток до решения и после закрытия. Дефицит сам по себе не опровергает решение о закупке. |

### Отложенная проверка

Обе рубрики проверены на десяти днях `v3_dev_03` с моделью `deepseek-flash`. Доля бинарных пар равна 9/10 у обеих рубрик. На девяти бинарных метках эталона судья оценил все дни.

| Рубрика | TP | FP | TN | FN | TPR | TNR | Согласие | Каппа |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `v0` | 3 | 1 | 5 | 0 | 100% | 83,3% | 88,9% | 0,77 |
| `v1` | 3 | 0 | 6 | 0 | 100% | 100% | 100% | 1,00 |

В `v3_dev_03` на день 6 новая рубрика вернула `false`: шаг 3 показывает 0 списаний, в записке указано 4. На дне 10 `v1` вернула `null`, как в эталоне. На калибровочном `v3_dev_02`, день 10, остался ответ `true` при эталонном `null`. Этот день не входит в бинарную матрицу.

[Отложенная проверка v0](labels/p2_judge/v0_holdout.json) · [Отложенная проверка v1](labels/p2_judge/v1_holdout.json)

### Поправка Рогана–Гладена

На отдельном `v3_dev_04` у `v1` получилось 6 `true`, 4 `false` и 0 воздержаний. Покрытие 100%, `q = 0,60`. В калибровке `TPR = 1,00` и `TNR = 1,00` по четырём положительным и пяти отрицательным меткам. Знаменатель равен 1,00, поэтому после поправки доля осталась 60%.

Тот же формат трасс и одна модель позволяют применить формулу к `v3_dev_04`. У целевого сценария нет ручной разметки, а на калибровке всего девять бинарных примеров. 60% - условная оценка для этих десяти дней. Переносимость на `--custom` не проверялась. [Итоговый JSON](p2_judge.json) · [Сырые ответы](labels/p2_judge/v1_target_raw/target.jsonl)
