from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Cloud SQL - Production (Cloud Run)
    cloud_sql_instance: str
    db_user: str
    db_pass: str
    db_name: str

    # Authentication
    external_api_key: str
    internal_api_key: str

    # Cloud Tasks
    cloud_tasks_project: str
    cloud_tasks_location: str
    cloud_tasks_queue: str
    worker_url: str

    # Phabricator
    phabricator_url: str
    phabricator_api_key: str

    # Bugzilla
    bugzilla_url: str
    bugzilla_api_key: str

    # Environment
    environment: str = "development"

    # Sentry
    sentry_dsn: str = "https://14980b902e7207de7ffe7f00ea5d8aef@o1069899.ingest.us.sentry.io/4510918097371136"

    # Cloud Run
    port: int = 8080

    # Agent settings
    todo_enabled: bool = True

    # Prepend severity YAML frontmatter to inline comments. Set this to `False`
    # if Phabricator cannot render the frontmatter.
    severity_frontmatter_enabled: bool = True

    # Build the review state of the revision on each run. Set this to `False` to
    # turn the feature off entirely, skipping its Conduit calls and queries.
    review_state_enabled: bool = True

    # Include human comments in the review state. Set this to `False` so that no
    # text written by a person reaches a prompt; Review Helper's threads remain.
    review_state_include_human_comments: bool = True

    # Show the review state to the review agent, so it follows reviewers and does
    # not repeat earlier comments. Set this to `False` to review without it. It is
    # off when the review state is disabled.
    review_state_in_prompt_enabled: bool = True

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()
