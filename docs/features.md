# Feature Overview

This page shows the main features of Structures. Click on a screenshot to see it in full size.

## Structure list

A list of all structures owned by your corporations, automatically synced with the game server. It includes Upwell structures, customs offices, starbases (POSes) and jump gates.

```{image} /_static/img/structure_list.png
:alt: structure list
:target: _static/img/structure_list.png
```

[Permissions](operations.md#permissions) define which structures a user can see, based on their corporation and alliance. You can organize and filter structures with your own [tags](user.md#structure-tags).

## Structure details

### Upwell structures

The fitting and contents of an Upwell structure, e.g. fuel blocks and ammo, and its current fuel usage:

```{image} /_static/img/structure_fitting.png
:alt: fitting of an Upwell structure
:target: _static/img/structure_fitting.png
```

### Customs offices

The tax rates and access settings of a customs office:

```{image} /_static/img/poco_details.png
:alt: customs office details
:target: _static/img/poco_details.png
```

You can also show customs offices to all your members on a [public page](user.md#public-customs-offices).

### Starbases

The fuel, modules and configuration of a starbase:

```{image} /_static/img/starbase_details.png
:alt: starbase details
:target: _static/img/starbase_details.png
```

## Notifications on Discord

Structures forwards notifications from the game to Discord channels:

```{image} /_static/img/discord_notification.png
:alt: notification on Discord
:target: _static/img/discord_notification.png
```

These categories are supported:

- Upwell structures
- Customs offices
- Starbases
- Moon mining
- Sovereignty
- Wars
- Corporation membership changes

You can configure [who gets pinged](user.md#message-rendering-and-pinging-on-discord), and add [more sync characters](user.md#multiple-sync-characters) to get notifications faster.

In addition, the app generates its own notifications:

- [Fuel alerts](user.md#structure-fuel-alerts) when structures or starbases run low on fuel (can replace the fuel notifications from the game)
- [Jump fuel alerts](user.md#jump-fuel-alerts) when jump gates run low on liquid ozone
- [Refueled notifications](user.md#refueled-notification) when a structure has been refueled (beta for starbases)
- Starbase reinforced (beta)

## Timers

Structures automatically creates [timers](user.md#timers) from notifications, e.g. when a structure is reinforced. This works with the [Structure Timers](https://allianceauth.readthedocs.io/en/latest/features/apps/timerboard.html) app included in Alliance Auth and with [Structure Timers II](https://github.com/AllianceAuth-Apps/aa-structuretimers).

## Monitoring

Users and admins are [notified](user.md#admin-status-notifications) when a token becomes invalid or the sync with the game server fails. The app recovers automatically from temporary SSO outages.

The [service status](user.md#service-monitoring) can also be monitored by third party tools.

## Localization

Structures is available in English and Russian. Other languages are partly translated or not translated yet. You can choose the [language](user.md#localization) separately for the website and for each Discord webhook.
