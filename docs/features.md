# Feature Overview

This page shows the main features of Structures. Click on a screenshot to see it in full size.

## Structure list

A list of all structures owned by your corporations, automatically synced with the game server. It includes Upwell structures, customs offices, skyhooks, starbases (POSes) and jump gates.

```{image} /_static/img/structure_list.png
:alt: structure list
:target: _static/img/structure_list.png
```

Each kind of structure has its own tab, and jump gates are listed only in the jump gates tab. For Upwell structures, starbases and jump gates, the list also shows when they run out of fuel and their current state. Reinforced structures are marked with a red bar on the left of their row, and a red badge on each tab shows how many structures in it are reinforced. For Upwell structures you can also see the [power mode](user.md#power-modes).

The jump gates tab also shows how much Liquid Ozone is left in each jump gate:

```{image} /_static/img/jump_gates.png
:alt: jump gates tab of the structure list
:target: _static/img/jump_gates.png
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

You can also show customs offices and skyhooks to all your members on a [public page](user.md#public-customs-offices).

### Starbases

The fuel, modules and configuration of a starbase:

```{image} /_static/img/starbase_details.png
:alt: starbase details
:target: _static/img/starbase_details.png
```

## Statistics

A summary of how many structures of each type every corporation owns, e.g. citadels, refineries and customs offices.

```{image} /_static/img/statistics.png
:alt: statistics
:target: _static/img/statistics.png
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
- Skyhooks
- Starbases
- Moon mining
- Sovereignty
- Wars
- Bills
- Corporation projects
- Corporation membership changes

You decide which notifications go to which channel: each Discord webhook has its own list of notification types, and you can assign webhooks to corporations or to individual structures.

You can also configure [who gets pinged](user.md#message-rendering-and-pinging-on-discord), and add [more sync characters](user.md#multiple-sync-characters) to get notifications faster.

In addition, the app generates its own notifications:

- [Fuel alerts](user.md#structure-fuel-alerts) when structures or starbases run low on fuel (can replace the fuel notifications from the game)
- [Jump fuel alerts](user.md#jump-fuel-alerts) when jump gates run low on liquid ozone
- [Refueled notifications](user.md#refueled-notification) when a structure has been refueled (beta for starbases)
- Starbase reinforced (beta)

## Timers

Structures automatically creates [timers](user.md#timers) from notifications, e.g. when a structure is reinforced. This works with the [Structure Timers](https://allianceauth.readthedocs.io/en/latest/features/apps/timerboard.html) app included in Alliance Auth and with [Structure Timers II](https://github.com/AllianceAuth-Apps/aa-structuretimers).

## Monitoring

Users and admins are [notified](user.md#admin-status-notifications) when a token becomes invalid. Admins are also notified when the sync with the game server fails. The app recovers automatically from temporary SSO outages.

The [service status](user.md#service-monitoring) can also be monitored by third party tools.

## Localization

Structures is available in English and Russian. Other languages are partly translated or not translated yet. You can choose the [language](user.md#localization) separately for the website and for each Discord webhook.
