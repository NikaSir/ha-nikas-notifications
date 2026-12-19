# Предложение добавления маршрута в канонический реестр

Проверен navigation/main.yaml на ревизии 9d05e54: маршрута центра пока нет.
Панель beta002 объявляет собственный прямой маршрут и возврат к /home/overview,
и регистрирует видимый вход в sidebar. При отдельном согласовании публикации
проверить отсутствие коллизии и предложить в spec.specialized_routes:

```yaml
    notifications:
      path: /dashboard-nikas-notifications
      safe_return_route: /home/overview
      parent_route: /home/overview
```

Это предложение, не изменение центрального репозитория.
