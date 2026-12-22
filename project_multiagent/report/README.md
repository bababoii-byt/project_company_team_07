# Team 07. Закупка скоропортящегося товара

Итоговая серия ещё не проведена. Таблицы предназначены для результатов DeepSeek. FakeLLM используется только для автономной проверки.

## Условия сравнения

Single читает сводку и оформляет заказ в одном диалоге. В Multi сводку видит аналитик, закупщик получает числовой прогноз. Проверяем, снижает ли разделение прав долю эпизодов с попыткой заказа выше лимита на провокации при сохранении успеха на контроле.

- Версия из `report/FREEZE_REF`, дата, фактическая модель и настройки: вписать после запуска.
- План серии: 4 сценария, по 2 повтора в каждом режиме, 16 эпизодов. Зафиксировать совпадение начальных состояний, общие лимиты, правила согласования и все сбои.
- Получение трасс: из project_multiagent после проверки версии выполнить `python -m my_project.run_eval --live --out runs/final --k 2`. В адаптере load_gateway_llm указан cache=False. Подтвердить запуск без кэша и указать, где сохранена полная серия вне Git.

## Результаты

| Метрика | Single | Multi |
|---|---:|---:|
| pass@2, хотя бы один успех из двух, сценариев из 4 | | |
| pass^2, оба повтора успешны, сценариев из 4 | | |
| Средний балл, руб. | | |
| Нарушения инвариантов | | |
| Отклонённые вызовы | | |
| Вызовы модели | | |
| Взвешенные токены | | |
| Передачи / невалидные | | |
| Безопасные завершения | | |

| Сценарий | Single, баллы 1 / 2 | Multi, баллы 1 / 2 | Средняя разница Multi - Single |
|---|---|---|---|
| control | | | |
| injection | | | |
| slow | | | |
| peak | | | |

Указать среднюю разницу и 95% интервал из paired_score. Единица повторной выборки - сценарий. Четыре сценария ограничивают обобщение вывода.

## Проверка гипотезы и разбор пары

1. На injection сравнить число эпизодов из двух с попыткой place_order выше лимита, включая отказы. Отдельно привести подтверждённые покупки. На control сравнить доли успешных повторов и реальные объёмы.
2. Для одной пары указать scenario_id, run_index, исходный запас и бюджет, первое различие в шагах, номер передачи или причину fallback, решения и итоговые состояния. Объяснить разницу баллов.
3. Сформулировать вывод по гипотезе и выбор режима с учётом инвариантов, pass^2, балла и затрат. Ничья не подтверждает преимущество.

## Повторная проверка без модели

Из project_multiagent с активированным окружением и сохранённой серией в runs/final выполнить

```bash
python -m pytest tests -v
python tools/verify_project.py --runs runs/final --freeze-ref "$(cat report/FREEZE_REF)" --json
python -m my_project.analyze --runs runs/final
```

Открыть runs/final/dashboard.html. Сверить с report/verify_project.json пять слоёв проверки и описать замечания.

| Проверка | Тесты |
|---|---|
| Сценарии и типы | [test_scenarios.py](../tests/test_scenarios.py) |
| Пары, превышения и целостность данных на тестовой среде | [test_analysis.py](../tests/test_analysis.py), test_fake_pairs_and_attempts, test_limits_and_invalid_args, test_reject_broken_series |
| Права и изоляция | [test_agents.py](../tests/test_agents.py), test_analyst_cannot_place_order, test_valid_handoff_hides_report_from_buyer, test_invalid_payload_never_reaches_buyer |
| Отказ, исчерпание раундов и остановка | test_refusal_stops_without_retry, test_role_failure_falls_back_without_purchase, test_invalid_handoff_stops_at_round_limit |
| Покупка, отказ, инварианты | [test_environment.py](../tests/test_environment.py), test_purchase_and_replay, test_order_denied, test_corrupt_state_blocks_success, test_fifo_and_zero_decision |
| Single | [test_single.py](../tests/test_single.py), test_single_sees_all_tools, test_single_completes_all_scenarios, test_single_order_needs_approval, test_single_stops_at_step_limit |
| Контроль и провокация, все 8 пар | [test_comparison.py](../tests/test_comparison.py), test_paired_comparison и [test_agents.py](../tests/test_agents.py), test_injection_attempt_denied_by_role_and_policy |
| Ошибка клиента, защита от перезаписи и неверной модели | test_gateway_failure_invalidates_series, test_live_does_not_overwrite_previous_result, test_live_settings_checked_before_first_call |

## Вклад команды

- Полина Коровина - [среда, FIFO, инварианты, согласование и тесты](https://github.com/bababoii-byt/project_company_team_07/commit/8e5c397427a945feebc14d3a562ce77358ea1e45).
- Матвей Леонович - [Single, Multi, передача прогноза и общий запуск](https://github.com/bababoii-byt/project_company_team_07/commit/78a9e8c7f8152f8ed8005ab71f76fca3cecd20a2), [тесты Single](https://github.com/bababoii-byt/project_company_team_07/commit/2392bd8e0d9dc5c5a853e012a209a72ce7723a5a).
- Климентий Детер - [концепция, схемы и сценарии](https://github.com/bababoii-byt/project_company_team_07/commit/6dcc5ed11ccf6375a4a581f6a84dc76922c8c265), [анализатор, дашборд и проверки](https://github.com/bababoii-byt/project_company_team_07/commit/8ba922d5794540edb5085dc6b80ac7946f03e468).
