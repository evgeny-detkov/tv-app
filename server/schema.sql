CREATE TABLE IF NOT EXISTS titles (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    folder_name VARCHAR(512) NOT NULL,
    display_name VARCHAR(512) NULL,
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_titles_folder (folder_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS seasons (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    title_id BIGINT NOT NULL,
    folder_name VARCHAR(512) NOT NULL,
    display_name VARCHAR(512) NULL,
    season_number INT NULL,
    sort_order INT NOT NULL DEFAULT 0,
    UNIQUE KEY uq_seasons_folder (title_id, folder_name),
    CONSTRAINT fk_seasons_title FOREIGN KEY (title_id) REFERENCES titles (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS episodes (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    season_id BIGINT NOT NULL,
    file_name VARCHAR(512) NOT NULL,
    relative_path VARCHAR(1024) NOT NULL,
    display_name VARCHAR(512) NULL,
    episode_number INT NOT NULL,
    duration_sec DOUBLE NULL,
    duration_override_sec DOUBLE NULL,
    present TINYINT NOT NULL DEFAULT 1,
    UNIQUE KEY uq_episodes_file (season_id, file_name),
    CONSTRAINT fk_episodes_season FOREIGN KEY (season_id) REFERENCES seasons (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS premieres (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    episode_id BIGINT NOT NULL,
    started_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_premieres_episode (episode_id),
    CONSTRAINT fk_premieres_episode FOREIGN KEY (episode_id) REFERENCES episodes (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rerun_days (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    day_date DATE NOT NULL,
    UNIQUE KEY uq_rerun_days_date (day_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS transition_items (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    boundary ENUM('same_title', 'between_titles', 'rerun_edge') NOT NULL,
    position INT NOT NULL,
    kind ENUM('jingle', 'ident') NOT NULL,
    file_name VARCHAR(512) NOT NULL,
    UNIQUE KEY uq_transition_pos (boundary, position)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS plan_publications (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    variant ENUM('queue', 'auto', 'ai') NOT NULL,
    published_at DATETIME(6) NOT NULL,
    horizon VARCHAR(32) NULL,
    note TEXT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS plan_slots (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    publication_id BIGINT NOT NULL,
    starts_at DATETIME(6) NOT NULL,
    ends_at DATETIME(6) NOT NULL,
    kind ENUM('episode', 'rerun', 'jingle', 'ident') NOT NULL,
    episode_id BIGINT NULL,
    branding_file VARCHAR(512) NULL,
    KEY ix_plan_slots_start (starts_at),
    CONSTRAINT fk_plan_slots_publication FOREIGN KEY (publication_id) REFERENCES plan_publications (id),
    CONSTRAINT fk_plan_slots_episode FOREIGN KEY (episode_id) REFERENCES episodes (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS queue_items (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    position INT NOT NULL,
    episode_id BIGINT NOT NULL,
    UNIQUE KEY uq_queue_position (position),
    CONSTRAINT fk_queue_episode FOREIGN KEY (episode_id) REFERENCES episodes (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ai_drafts (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    horizon ENUM('day', 'week', 'month', 'quarter') NOT NULL,
    body_json JSON NOT NULL,
    comment TEXT NULL,
    violation TEXT NULL,
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS generator_templates (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(200) NOT NULL,
    settings_json JSON NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS channel_state (
    id TINYINT PRIMARY KEY,
    active_variant ENUM('queue', 'auto', 'ai') NULL,
    active_publication_id BIGINT NULL,
    CONSTRAINT fk_channel_publication FOREIGN KEY (active_publication_id) REFERENCES plan_publications (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO channel_state (id, active_variant, active_publication_id)
VALUES (1, NULL, NULL);

CREATE TABLE IF NOT EXISTS episode_names (
    title_id BIGINT NOT NULL,
    season_position INT NOT NULL,
    episode_number INT NOT NULL,
    display_name VARCHAR(512) NOT NULL,
    PRIMARY KEY (title_id, season_position, episode_number),
    CONSTRAINT fk_episode_names_title FOREIGN KEY (title_id) REFERENCES titles (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
