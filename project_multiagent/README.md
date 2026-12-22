# Итоговый проект. Свободная мультиагентная система

## Старт team_07

[Концепция и интерфейсы](docs/concept.md) | [План команды](../docs/Финальный_проект_team_07.md) | [Задание](задание_проект.md) | [Исходный каркас](https://github.com/paNikitin/asbiz/tree/c08ed161c83b9acbbead02378f8b06fe343d62e4/project_multiagent)

Готовы общие схемы и четыре сценария закупки. Можно запускать тесты. Для сравнения Single и Multi ещё нужны среда, инструменты, агенты и ответы FakeLLM.

| Каталог или файл | Назначение |
| --- | --- |
| `framework/` | Среда, инструменты, передача данных между ролями и запуск парного сравнения. |
| `my_project/` | Заготовка для кода команды. Заполните места `TODO`. |
| `tests/` | Автономные проверки каркаса. Добавьте тесты собственной реализации. |
| `tools/verify_project.py` | Скрипт проверки проекта и результатов сравнения. |
| `examples/` | Шаблоны [концепции](examples/concept_template.md), [слайдов](examples/slides_outline_template.md) и [критерии защиты](examples/defense_rubric.md). |
| `задание_проект.md` | Требования, порядок работы, сдача и защита. |

## Запуск своего проекта

Нужен Python 3.11 или новее. Выполняйте команды из корня командного репозитория.

```bash
cd project_multiagent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r ../requirements.txt
python -m pytest tests -v
```

Тесты каркаса проходят без заполнения `my_project/`. Прежде чем запускать следующую команду, заполните `my_project/`, в том числе сценарии и подставные ответы `FakeLLM`:

```bash
python -m my_project.run_eval --out runs/my_project --k 2
```

Скрипт сохраняет трассы в `runs/my_project/single/traces.jsonl` и `runs/my_project/multi/traces.jsonl`, а сводку в `runs/my_project/eval_summary.json`. Способ просмотра трасс команда выбирает сама. Подставные ответы подходят для отладки, но не заменяют итоговую серию.

## Запуск с моделью DeepSeek

Используем пакет `../desk` командного репозитория. Настройте `LLM_BASE_URL`, `LLM_API_KEY` и `LLM_MODEL=deepseek-flash` в окружении или локальном `.env`. Не выводите значения и не добавляйте `.env` в Git. Адаптер отключает кэш ответов (`cache=False`). Если пакет `desk` не установлен в окружении, добавьте его родительский каталог в `PYTHONPATH`, как в задании.

Зафиксируйте концепцию, код, сценарии и тесты по [заданию](задание_проект.md) и сохраните хэш коммита в `report/FREEZE_REF`. После проверки `git diff`, описанной в задании, запустите итоговое сравнение и проверьте результаты:

```bash
export PYTHONPATH="..:${PYTHONPATH:-}"
FREEZE_REF=$(<report/FREEZE_REF)
python -m my_project.run_eval --live --out runs/final --k 2
python tools/verify_project.py --runs runs/final --freeze-ref "$FREEZE_REF" --json > report/verify_project.json
```

Скрипт сам не обращается к модели; тесты команды должны работать без сети. Счётчик включает тесты каркаса и не подтверждает, что команда добавила пять собственных тестов и использовала в них `FakeLLM`. В слое `architecture_and_freeze` значение `freeze: see_issues` отсылает к замечаниям всего слоя, в том числе к проверкам ролей и сообщений. Проверка коммита сопоставляет только концепцию; проверяйте неизменность кода и тестов отдельно через `git diff`.
