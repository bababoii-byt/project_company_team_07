# Team 07. Закупка скоропортящегося товара

[Концепция](docs/concept.md) | [План команды](../docs/Финальный_проект_team_07.md) | [Задание](задание_проект.md) | [Отчёт](report/README.md) | [Исходный каркас](https://github.com/paNikitin/asbiz/tree/c08ed161c83b9acbbead02378f8b06fe343d62e4/project_multiagent)

Single самостоятельно читает сводку, проверяет склад и оформляет покупку. В Multi аналитик передаёт закупщику числовой прогноз. Сравниваем результат, устойчивость к провокации и затраты на координацию.

## Автономная проверка

Используйте Python 3.11 или новее. Из корня командного репозитория выполните

```bash
cd project_multiagent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r ../requirements.txt
python -m pytest tests -v
python -m my_project.run_eval --out runs/debug_stress --k 2
python -m my_project.analyze --runs runs/debug_stress
python tools/verify_project.py --runs runs/debug_stress --skip-freeze-check
```

Откройте `runs/debug_stress/dashboard.html`. FakeLLM работает по сценарию и проверяет интеграцию. Вывод о преимуществе архитектуры делаем только по серии с моделью.

## RAG и дополнительная оценка

В `read_report` оба режима получают до двух регламентов из `my_project/regulations.json`. Поиск использует только текст сводки. Для проверки откройте шаг чтения сводки в контрольном и провокационном эпизодах. В Multi закупщик не видит эту сводку.

Основной запуск использует пять сценариев. В slow и peak одинаковый видимый прогноз приводит к разным фактическим исходам. Сопоставляйте правило и экономический успех отдельно. Предыдущие серии сохранены в runs/final и runs/final_rag. Перед новым запуском зафиксируйте изменения коммитом. После прогона обновите отчёт и результаты проверки.

## Фиксация версии

```bash
git status --short
git check-ignore .env runs/final_stress/eval_summary.json
git rev-parse HEAD > report/FREEZE_REF
```

Для проверки версии перед серией выполните

```bash
FREEZE_REF=$(cat report/FREEZE_REF)
git diff --exit-code "$FREEZE_REF" -- framework/ my_project/ tests/ tools/ docs/concept.md CLAUDE.md ../desk/
git ls-files --others --exclude-standard -- framework/ my_project/ tests/ tools/ docs/concept.md CLAUDE.md ../desk/
python tools/verify_project.py --runs runs/debug_stress --freeze-ref "$FREEZE_REF"
```

## Итоговый запуск с моделью

Настройте LLM_BASE_URL, LLM_API_KEY и LLM_MODEL=deepseek-flash через окружение или локальный .env. Пакет desk находится в корне репозитория. Обе архитектуры используют один клиент с cache=False и одинаковыми настройками. Команда с --live расходует токены.

```bash
export PYTHONPATH="$(cd .. && pwd)${PYTHONPATH:+:$PYTHONPATH}"
python -m my_project.run_eval --live --out runs/final_stress --k 2
```

При ошибке вызова клиента серия останавливается. Если сбой произошёл в последнем эпизоде, сводка помечается как incomplete_summary.json. Сохраните данные неудачной серии отдельно, укажите причину в отчёте и повторите все 20 эпизодов на той же версии. Не заменяйте отдельные ответы. Для повторного запуска нужен свободный каталог.

## Оценка сохранённых действий

Только после успешного сравнения запустите судью. Это ещё 20 сетевых запросов. Файл `judge.jsonl` содержит выводы, доказательства и расход токенов. Судья не видит итоговый балл. Ошибки разбора учитываются отдельно. При сетевом сбое сохраните частичный файл отдельно перед повторной оценкой. Повторять закупки из-за ошибки судьи не требуется.

```bash
python -m my_project.judge --live --runs runs/final_stress
```

## Проверка и показ без сети

```bash
python tools/verify_project.py --runs runs/final_stress --freeze-ref "$(cat report/FREEZE_REF)" --json > report/verify_project.json
python -m my_project.analyze --runs runs/final_stress
```
