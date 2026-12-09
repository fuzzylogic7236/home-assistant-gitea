# Gitea repository tracker

A Home Assistant custom integration that turns your Gitea server into a set of
intuitive, per-repository sensors: open issues, open pull requests, stars,
forks, watchers, latest release, last commit and the latest Gitea Actions
workflow run — plus a sensor reporting your Gitea server version.

Works with any recent Gitea server, including Gitea 28.x.

Maintained by [@fuzzylogic7236](https://github.com/fuzzylogic7236).
Forked from [youdroid/home-assistant-gitea](https://github.com/youdroid/home-assistant-gitea).

## Installation

1. Install via [HACS](https://hacs.xyz/) (add
   `https://github.com/fuzzylogic7236/home-assistant-gitea` as a custom
   repository) or copy
   [`custom_components/gitea`](custom_components/gitea) into your Home Assistant
   `custom_components/` folder.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration** and search for **Gitea**.
4. Enter your server details:
   - **Host**: hostname or IP of your Gitea server (without `http://`).
   - **Port** / **Protocol**: e.g. `3000` / `http` for a default local install.
   - **Access token**: a Gitea token with read access
     (**Settings → Applications → Generate New Token** in Gitea).
5. Pick the repositories to track from the list. The list is built from your
   token and includes every repository you can access: owned, organization,
   and collaborator repositories.

Each repository gets its own device, grouping all of its sensors together.

### Reconfiguring tracked repositories

You can change which repositories are tracked at any time without deleting the
integration: go to **Settings → Devices & Services → Gitea → Configure**, pick
the new set of repositories, and save. The integration reloads automatically —
sensors for removed repositories are deleted and newly added repositories get
their own device and sensors.

### Migrating from YAML

The old `sensor: - platform: gitea` YAML configuration is deprecated. On
startup it is automatically imported into the UI and a repair notification is
shown — simply remove the YAML block and restart. No manual re-configuration is
needed.

## Sensors

Per repository (one device per repo):

| Sensor | State | Attributes |
| --- | --- | --- |
| Repository | Default branch | description, owner, repository URL, private/mirror flags, size, last update |
| Open issues | Number of open issues | — |
| Open pull requests | Number of open PRs | — |
| Stars | Star count | — |
| Forks | Fork count | — |
| Watchers | Watcher count | — |
| Latest release | Tag name (e.g. `v1.4.0`) | name, published date, author, URL, prerelease/draft flags |
| Last commit | Short SHA | full SHA, message, author, date, URL |
| Latest workflow run | `success`, `failure`, `running`, … | run number, title, triggering event, branch, URL, updated at |

The *Latest workflow run* sensor uses the Gitea Actions API. It is shown as
unavailable when Actions is disabled on the repository or no run exists yet.

Per server (one device per Gitea instance):

| Sensor | State |
| --- | --- |
| Gitea version | Server version (e.g. `28.0.0`) |

All sensors poll the server every 60 seconds.

## Example automations

The examples below assume a repository `user/crazy_repo`. Your entity IDs will
look like `sensor.user_crazy_repo_latest_workflow_run` — check
**Settings → Devices & Services → Entities** for the exact names.

### 🚨 Notify when a CI run fails

```yaml
automation:
  - alias: "Gitea: CI failed on crazy_repo"
    triggers:
      - trigger: state
        entity_id: sensor.user_crazy_repo_latest_workflow_run
        to: "failure"
    actions:
      - action: persistent_notification.create
        data:
          title: "❌ CI failed: crazy_repo"
          message: >
            Run #{{ state_attr('sensor.user_crazy_repo_latest_workflow_run', 'run_number') }}
            ({{ state_attr('sensor.user_crazy_repo_latest_workflow_run', 'title') }})
            failed on branch
            {{ state_attr('sensor.user_crazy_repo_latest_workflow_run', 'branch') }}.
            {{ state_attr('sensor.user_crazy_repo_latest_workflow_run', 'url') }}
```

Swap `persistent_notification.create` for `notify.notify` (or your mobile app
notify service) to get a push notification instead.

### 🏷️ Notify when a new release is published

```yaml
automation:
  - alias: "Gitea: new release of crazy_repo"
    triggers:
      - trigger: state
        entity_id: sensor.user_crazy_repo_latest_release
        not_to:
          - unknown
          - unavailable
    actions:
      - action: persistent_notification.create
        data:
          title: "🏷️ New release: {{ states('sensor.user_crazy_repo_latest_release') }}"
          message: >
            {{ state_attr('sensor.user_crazy_repo_latest_release', 'name') }}
            published at
            {{ state_attr('sensor.user_crazy_repo_latest_release', 'published_at') }}.
            {{ state_attr('sensor.user_crazy_repo_latest_release', 'url') }}
```

### 🐛 Alert when open issues pile up

```yaml
automation:
  - alias: "Gitea: too many open issues"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.user_crazy_repo_open_issues
        above: 20
    actions:
      - action: persistent_notification.create
        data:
          title: "🐛 Issue backlog growing"
          message: "crazy_repo now has {{ states('sensor.user_crazy_repo_open_issues') }} open issues."
```

### ⏳ Stale pull request reminder

Ping yourself when PRs have been waiting for review for more than two days:

```yaml
automation:
  - alias: "Gitea: stale pull requests"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.user_crazy_repo_open_pull_requests
        above: 0
        for: "48:00:00"
    actions:
      - action: persistent_notification.create
        data:
          title: "⏳ Pull requests waiting"
          message: "{{ states('sensor.user_crazy_repo_open_pull_requests') }} PR(s) on crazy_repo have been open for over 2 days."
```

### ⭐ Weekly stars & forks digest

```yaml
automation:
  - alias: "Gitea: weekly popularity digest"
    triggers:
      - trigger: time
        at: "09:00:00"
    conditions:
      - condition: time
        weekday: [mon]
    actions:
      - action: persistent_notification.create
        data:
          title: "⭐ Weekly Gitea digest"
          message: >
            crazy_repo: {{ states('sensor.user_crazy_repo_stars') }} stars,
            {{ states('sensor.user_crazy_repo_forks') }} forks,
            {{ states('sensor.user_crazy_repo_watchers') }} watchers.
```

> Tip: store last week's star count in an `input_number` helper and update it at
> the end of this automation to report *gained* stars instead of totals.

### 🟢 All-clear when CI recovers

```yaml
automation:
  - alias: "Gitea: CI green again"
    triggers:
      - trigger: state
        entity_id: sensor.user_crazy_repo_latest_workflow_run
        from: "failure"
        to: "success"
    actions:
      - action: persistent_notification.create
        data:
          title: "✅ CI green again"
          message: "crazy_repo run #{{ state_attr('sensor.user_crazy_repo_latest_workflow_run', 'run_number') }} passed."
```

## Lovelace example

No custom cards needed — a standard entities card per repository works great:

```yaml
type: entities
title: crazy_repo
entities:
  - entity: sensor.user_crazy_repo_repository
  - entity: sensor.user_crazy_repo_open_issues
  - entity: sensor.user_crazy_repo_open_pull_requests
  - entity: sensor.user_crazy_repo_stars
  - entity: sensor.user_crazy_repo_forks
  - entity: sensor.user_crazy_repo_latest_release
  - entity: sensor.user_crazy_repo_last_commit
  - entity: sensor.user_crazy_repo_latest_workflow_run
```

Or a glance card for a compact dashboard of several repos:

```yaml
type: glance
title: Gitea
entities:
  - entity: sensor.user_crazy_repo_open_issues
  - entity: sensor.user_awesome_repo_open_issues
  - entity: sensor.user_crazy_repo_stars
  - entity: sensor.user_awesome_repo_stars
```
