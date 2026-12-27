# Event Creator

This is an automation tool that will create an event in multiple services/calendars on your behalf. It was created for the volunteers at [MakeICT](http://makeict.org) to make their lives a little easier and their calendars more consistent.

## Running it

The app ships as a container image, `ghcr.io/jvishnefske/event-creator`, published and
signed by CI from `main`. Hosts run it with Podman and update it without git: see
[deploy/README.md](deploy/README.md).

### Configuration

Settings are read, in increasing priority, from:

1. the INI file at `EVENT_CREATOR_SETTINGS` (container default
   `/etc/event-creator/settings.ini`, mounted read-only) - start from
   [settings.example.ini](settings.example.ini);
2. the runtime state file at `EVENT_CREATOR_STATE` (tokens the app refreshes itself);
3. environment variables `EVENT_CREATOR__<SECTION>__<OPTION>` - put secrets here, e.g.
   `EVENT_CREATOR__GENERAL__SECRET_KEY`, `EVENT_CREATOR__PLUGIN_WILDAPRICOT__API_KEY`.

Other environment variables: `EVENT_CREATOR_UPLOAD_DIR` (event pictures),
`EVENT_CREATOR_GOOGLE_CREDENTIALS_DIR` (`credentials.json` OAuth client and the `token.json`
the Google plugins write), `EVENT_CREATOR_LOG_LEVEL`, `EVENT_CREATOR_MIGRATE=0` to skip the
database migration at container start. Debug mode is never enabled by the app.

### Local development

```sh
git submodule update --init
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
cp settings.example.ini src/settings.ini   # fill in; set "Secure cookies = false" for http
export EVENT_CREATOR__GENERAL__SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
cd src && python populate_db.py && flask --app main run
```

Checks run in CI (`.github/workflows/ci.yml`): `ruff check`, `ruff format --check`, `bandit`,
`shellcheck`, `pytest`, `pip-audit`, and a container build + smoke test. `.github/workflows/sonar.yml`
runs the tests with coverage and sends them to SonarCloud (settings in `sonar-project.properties`;
needs the `SONAR_TOKEN` secret). Dependencies are pinned
with hashes; regenerate with
`uv pip compile --generate-hashes --python-version 3.12 requirements.in -o requirements.txt`
(likewise `requirements-dev.in`, `requirements-fuzz.in`).

`fuzz/` holds [atheris](https://github.com/google/atheris) targets for description/HTML
handling (`text_to_html`, `event_summary`), settings parsing and the calendar's date
parameters; `.github/workflows/fuzz.yml` runs each for 60 s on every push and pull request and
10 minutes daily. Locally:
`pip install --require-hashes -r requirements-fuzz.txt && python fuzz/fuzz_text_to_html.py fuzz/corpus/text_to_html -max_total_time=60`.

Event descriptions are plain text: `<`, `>` and `&` are shown literally on every platform,
line breaks are kept and bare `http(s)://` links become links.

## Usage

1. Log in
2. Navigate to 'Create Event' page
3. Choose a template and enter event details
4. Choose platforms to post to
5. Submit event
6. Sync event

## Contributing

1. Fork it!
2. Create your feature branch: `git checkout -b my-new-feature`
3. Commit your changes: `git commit -am 'Add some feature'`
4. Push to the branch: `git push origin my-new-feature`
5. Submit a pull request :D

### Plugins
To add support for a new calendar or service, you should create a plugin. Plugins are loaded dynamically during runtime from the plugins folder. The best way to start is to probably copy an existing plugin.

## History
### v3.0
* Converted into a Flask web app
* Authenticates users against WildApricot
* Shared templates
* Built-in calendar and upcoming events pages

### v2.1
* Error messages on publishing errors
* Simple form validation
* Proper logging
* Presistent Google apps credentials
* Improved Google apps authentication workflow

### v2.0
* Ground-up rewrite
* Desktop GUI
* Drop Google Apps Script web integration
* WildApricot API
* Plugin system
* Templates

### v1.0
* Shh bby is ok

## Credits
* Software: Dominic Canare [<dom@greenlightgo.org>], Christian Kindel, Steve Owens
* Testing: Tom McGuire, MakeICT Events Team
