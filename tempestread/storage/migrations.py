"""The database layout. Each step runs once, in order; never change a step that was released."""

STEPS = [
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    -- A series groups the volumes or chapters of one work. A single book is a series with one item.
    CREATE TABLE series (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,              -- book, lightnovel, manga, comic
        title TEXT NOT NULL,
        group_key TEXT NOT NULL,         -- normalized name that new files are matched against
        author TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        cover TEXT,                      -- file name in the covers folder, chosen by the user
        status TEXT NOT NULL DEFAULT 'auto',   -- auto (from the items), or a status chosen by the user
        favorite INTEGER NOT NULL DEFAULT 0,
        split INTEGER NOT NULL DEFAULT 0,      -- show its items one by one in the library
        direction TEXT,                  -- manga: rtl, ltr or vertical; NULL follows the setting
        anilist_id INTEGER,
        anilist_state TEXT NOT NULL DEFAULT 'none',  -- none, linked, unsure, off
        anilist_title TEXT,
        anilist_units TEXT,              -- JSON: chapters, volumes, status of the work on AniList
        anilist_candidates TEXT,         -- JSON: the choices when the match was unsure
        added TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX series_group ON series (kind, group_key);

    -- A file (or folder of pictures) that can be read.
    CREATE TABLE items (
        id TEXT PRIMARY KEY,
        series_id TEXT NOT NULL REFERENCES series (id) ON DELETE CASCADE,
        path TEXT NOT NULL UNIQUE,
        format TEXT NOT NULL,            -- epub, cbz, folder
        title TEXT NOT NULL,
        author TEXT NOT NULL DEFAULT '',
        publisher TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT '',
        volume REAL,
        chapter REAL,
        size INTEGER NOT NULL DEFAULT 0,
        fingerprint TEXT NOT NULL,       -- size and a hash of the start, to find duplicates
        cover TEXT,
        pages INTEGER NOT NULL DEFAULT 0, -- pictures of a comic, chapters of a book
        rtl INTEGER,                     -- the file says it is read right to left
        added TEXT NOT NULL,
        opened TEXT,
        finished TEXT,
        status TEXT NOT NULL DEFAULT 'unread',  -- unread, reading, finished, on_hold, abandoned
        progress REAL NOT NULL DEFAULT 0,       -- 0 to 1
        position TEXT,                   -- JSON: where the reader was
        seconds INTEGER NOT NULL DEFAULT 0,     -- time spent reading
        missing INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX items_series ON items (series_id);
    CREATE INDEX items_fingerprint ON items (fingerprint);

    CREATE TABLE marks (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
        kind TEXT NOT NULL,              -- bookmark or note
        position TEXT NOT NULL,          -- JSON, as items.position
        label TEXT NOT NULL DEFAULT '',  -- chapter or page, for the list
        quote TEXT NOT NULL DEFAULT '',  -- selected text
        note TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL
    );
    CREATE INDEX marks_item ON marks (item_id);

    -- Reading sessions, for history and statistics.
    CREATE TABLE sessions (
        item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
        day TEXT NOT NULL,
        seconds INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (item_id, day)
    );

    -- Progress that still has to reach AniList, for example because the computer was offline.
    CREATE TABLE anilist_queue (
        series_id TEXT PRIMARY KEY REFERENCES series (id) ON DELETE CASCADE,
        chapters INTEGER,
        volumes INTEGER,
        finished INTEGER NOT NULL DEFAULT 0,
        day TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        problem TEXT
    );
    """,
    # 2: highlights. A mark of kind "highlight" (or a note on a selection) has a colour and the place of the text.
    """
    ALTER TABLE marks ADD COLUMN color TEXT NOT NULL DEFAULT '';
    """,
    # 3: collections of series, in the reader's own order.
    """
    CREATE TABLE collections (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        cover TEXT,
        position INTEGER NOT NULL DEFAULT 0,
        created TEXT NOT NULL
    );
    CREATE TABLE collection_series (
        collection_id TEXT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
        series_id TEXT NOT NULL REFERENCES series (id) ON DELETE CASCADE,
        position INTEGER NOT NULL DEFAULT 0,
        added TEXT NOT NULL,
        PRIMARY KEY (collection_id, series_id)
    );
    CREATE INDEX collection_series_series ON collection_series (series_id);
    """,
]
