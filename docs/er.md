# База данных мессенджера

Пользователь может участвовать в нескольких чатах. Каждая строка `chat_participants` связывает одного пользователя с одним чатом. Ограничение `UNIQUE (chat_id, user_id)` исключает повторное вступление при уже существующей записи.

```mermaid
erDiagram
    users ||..o{ chat_participants : "участвует"
    chats ||..o{ chat_participants : "включает участников"
    chats ||..o{ messages : "содержит"
    users ||..o{ messages : "отправляет"
    messages |o..o{ messages : "получает ответы"
    messages |o..o{ attachments : "содержит вложения"
    users ||..o{ attachments : "загружает"

    users {
        integer id PK
        uuid uuid UK
        varchar(50) username UK
        varchar(100) email UK
        varchar(255) hashed_password
        varchar(255) avatar_url "NULL"
        varchar(100) full_name "NULL"
        varchar(255) bio "NULL"
        boolean is_active
        timestamptz last_seen_at "NULL"
        timestamptz created_at
        timestamptz updated_at
        timestamptz deleted_at "NULL"
    }
    chats {
        integer id PK
        uuid uuid UK
        varchar(100) name "NULL"
        boolean is_group
        timestamptz created_at
        timestamptz updated_at
    }
    chat_participants {
        integer id PK
        integer chat_id FK
        integer user_id FK
        timestamptz joined_at
        bigint last_read_message_id
        timestamptz last_read_at
    }
    messages {
        bigint id PK
        integer chat_id FK
        integer sender_id FK
        text content "NULL, зашифровано"
        timestamptz created_at
        timestamptz edited_at "NULL"
        timestamptz deleted_at "NULL"
        bigint reply_to_id FK "NULL"
    }
    attachments {
        bigint id PK
        uuid uuid UK
        integer uploader_id FK
        bigint message_id FK "NULL"
        varchar(10) kind
        text file_name "зашифровано"
        varchar(100) mime_type
        bigint size "байты"
        varchar(64) storage_key UK
        integer width "NULL"
        integer height "NULL"
        boolean has_thumbnail
        timestamptz created_at
    }
```

**Обозначения.** PK — первичный ключ, FK — внешний ключ, UK — уникальное поле. Пометка NULL означает, что значение можно не указывать. Две черты означают ровно одну запись, кружок с чертой — ноль или одну, кружок с развилкой — ноль или несколько.

## Как читать связи

- **Ответы.** `messages.reply_to_id` ссылается на `messages.id`. У сообщения может быть много ответов. При физическом удалении оригинала PostgreSQL обнуляет ссылку в ответах.
- **Вложения.** Файл можно загрузить до отправки сообщения. В этот момент `uploader_id` уже известен, а `message_id` ещё равен NULL.
- **Прочтение.** У каждого участника чата своя закладка: `last_read_message_id` — до какого сообщения включительно он дочитал, `last_read_at` — когда закладка обновилась. До первого прочтения оба поля равны `NULL`. При миграции старую историю считаем прочитанной.
- **Онлайн.** В таблице `users` хранится время последнего посещения. Текущий статус приложение вычисляет по открытым WebSocket-соединениям.

Источники схемы — [модели SQLAlchemy](../backend/app/models/) и [миграции Alembic](../backend/alembic/versions/).
