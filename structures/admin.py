"""Admin site for Structures."""

import functools
import statistics

from typing_extensions import override

from django import forms
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.db import models
from django.db.models import Prefetch
from django.db.models.functions import Lower
from django.utils.html import format_html
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from eveuniverse.models import EveEntity

from allianceauth.eveonline.models import EveAllianceInfo, EveCorporationInfo
from allianceauth.services.hooks import get_extension_logger
from app_utils.django import admin_boolean_icon_html

from structures import app_settings, tasks
from structures.core.notification_types import NotificationType
from structures.models import (
    FuelAlert,
    FuelAlertConfig,
    GeneratedNotification,
    JumpFuelAlert,
    JumpFuelAlertConfig,
    Notification,
    Owner,
    OwnerCharacter,
    PocoDetails,
    StarbaseDetail,
    Structure,
    StructureItem,
    StructureService,
    StructureTag,
    Webhook,
)

logger = get_extension_logger(__name__)


def lines_sorted_html(items: list) -> str:
    """Format list into HTML with one item per line."""
    return format_html("<br>".join(sorted(items, key=str.casefold)))


class BaseFuelAlertAdmin(admin.ModelAdmin):
    """Base admin for fuel alerts, which are read-only."""

    list_display = ("config", "_owner", "structure")
    list_select_related = (
        "config",
        "structure",
        "structure__owner",
        "structure__eve_solar_system",
        "structure__owner__corporation",
    )
    list_filter = (
        ("config", admin.RelatedOnlyFieldListFilter),
        ("structure", admin.RelatedOnlyFieldListFilter),
        ("structure__owner", admin.RelatedOnlyFieldListFilter),
    )
    ordering = ("config", "structure")

    @admin.display(description=_("owner"))
    def _owner(self, obj):
        return obj.structure.owner

    def has_add_permission(self, *args, **kwargs) -> bool:
        return False

    def has_change_permission(self, *args, **kwargs) -> bool:
        return False


if settings.DEBUG:

    @admin.register(FuelAlert)
    class StructureFuelAlertAdmin(BaseFuelAlertAdmin):
        """Admin for structure fuel alerts (debug mode only)."""

        list_display = (*BaseFuelAlertAdmin.list_display, "hours")
        ordering = (*BaseFuelAlertAdmin.ordering, "-hours")

    @admin.register(JumpFuelAlert)
    class JumpFuelAlertAdmin(BaseFuelAlertAdmin):
        """Admin for jump fuel alerts (debug mode only)."""


class BaseFuelAlertConfigAdmin(admin.ModelAdmin):
    """Base admin for fuel alert configs."""

    list_display = (
        "channel_ping_type",
        "_color",
        "is_enabled",
    )
    list_select_related = True
    list_filter = ("is_enabled",)
    actions = ("send_fuel_notifications",)
    fieldsets = (
        (_("Discord"), {"fields": ("channel_ping_type", "color")}),
        (_("General"), {"fields": ("is_enabled",)}),
    )

    @admin.display(ordering="pk", description=_("id"))
    def _id(self, obj):
        return f"#{obj.pk}"

    @admin.display(ordering="color", description=_("color"))
    def _color(self, obj):
        color = Webhook.Color(obj.color)
        return format_html(
            '<span style="color: {};">&#9646;</span>{}',
            color.css_color,
            color.label,
        )

    @admin.action(description=_("Sent fuel notifications for selected configuration"))
    def send_fuel_notifications(self, request, queryset):
        item_count = 0
        for obj in queryset:
            obj.send_new_notifications(force=True)
            item_count += 1
        tasks.send_queued_messages_for_webhooks(Webhook.objects.filter(is_active=True))
        self.message_user(
            request,
            _("Started sending fuel notifications for %d configurations") % item_count,
        )


@admin.register(FuelAlertConfig)
class StructureFuelAlertConfigAdmin(BaseFuelAlertConfigAdmin):
    """Admin for structure fuel alert configs."""

    list_display = (
        "_id",
        "start",
        "end",
        "repeat",
        *BaseFuelAlertConfigAdmin.list_display,
    )
    fieldsets = (
        (
            _("Timing"),
            {
                "description": _(
                    "Timing configuration for sending fuel notifications. "
                    "Note that the first notification will be sent at the exact "
                    "start hour, and the last notification will be sent one repeat "
                    "before the end hour."
                ),
                "fields": ("start", "end", "repeat"),
            },
        ),
        *BaseFuelAlertConfigAdmin.fieldsets,
    )


@admin.register(JumpFuelAlertConfig)
class JumpFuelAlertConfigAdmin(BaseFuelAlertConfigAdmin):
    """Admin for jump fuel alert configs."""

    list_display = (
        "_id",
        "_threshold",
        *BaseFuelAlertConfigAdmin.list_display,
    )
    fieldsets = (
        ("Fuel levels", {"description": ("tbd."), "fields": ("threshold",)}),
        *BaseFuelAlertConfigAdmin.fieldsets,
    )

    @admin.display(ordering="threshold", description=_("threshold"))
    def _threshold(self, obj) -> str:
        return f"{obj.threshold:,}"


class RenderableNotificationFilter(admin.SimpleListFilter):
    """Filter notifications by whether they can be rendered."""

    title = _("can be send")
    parameter_name = "notification_renderable"

    def lookups(self, request, model_admin):
        return (
            ("yes", _("yes")),
            ("no", _("no")),
        )

    def queryset(self, request, queryset):
        """Return the filtered queryset"""
        if self.value() == "yes":
            return queryset.annotate_can_be_rendered().filter(can_be_rendered_2=True)
        if self.value() == "no":
            return queryset.annotate_can_be_rendered().filter(can_be_rendered_2=False)
        return queryset


class NotificationBaseAdmin(admin.ModelAdmin):
    """Base admin for notifications."""

    list_display = (
        "_notification_id",
        "timestamp",
        "owner",
        "notif_type",
        "_webhooks",
        "_structures",
        "_is_sent",
        "_is_timer_added",
    )
    list_filter = (
        ("owner", admin.RelatedOnlyFieldListFilter),
        RenderableNotificationFilter,
        "is_sent",
        "notif_type",
    )
    ordering = ["-timestamp"]
    actions = (
        "mark_as_sent",
        "mark_as_unsent",
        "send_to_configured_webhooks",
        "add_or_remove_timer",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related(
            "owner__webhooks",
            "structures",
            "structures__eve_solar_system",
            "structures__eve_type",
            "structures__eve_type__eve_group",
            Prefetch(
                "structures",
                queryset=Structure.objects.filter(webhooks__isnull=False),
                to_attr="structures_with_webhooks",
            ),
        ).select_related("owner", "owner__corporation")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description=_("notification ID"))
    def _notification_id(self, obj: Notification):
        return obj.notification_id

    @admin.display(description=_("webhooks"))
    def _webhooks(self, obj: Notification):
        if not obj.can_be_rendered:
            return format_html("<i>{}</i>", _("N/A"))
        webhooks_qs = obj.owner.webhooks.all()
        if obj.structures_with_webhooks:
            webhooks_qs = Webhook.objects.none()
            for structure in obj.structures_with_webhooks:
                webhooks_qs |= structure.webhooks.all()
        names = list(
            {
                webhook.name
                for webhook in webhooks_qs
                if obj.notif_type in webhook.notification_types
            }
        )
        if not names:
            return format_html(
                '<b><span style="color: orange">⚠ {}</span></b>', _("Not configured")
            )
        return lines_sorted_html(names)

    @admin.display(description=_("structures"))
    def _structures(self, obj: Notification) -> str | None:
        if obj.is_structure_related:
            structures = [str(structure) for structure in obj.structures.all()]
            return lines_sorted_html(structures) if structures else "?"
        return None

    @admin.display(description=_("is sent"))
    def _is_sent(self, obj: Notification):
        value = obj.is_sent if obj.can_be_rendered else None
        return admin_boolean_icon_html(value)

    @admin.display(description=_("is timer added"))
    def _is_timer_added(self, obj: Notification):
        value = obj.is_timer_added if obj.can_have_timer else None
        return admin_boolean_icon_html(value)

    @admin.action(description=_("Mark selected notifications as sent"))
    def mark_as_sent(self, request, queryset):
        queryset.update(is_sent=True)
        notif_count = queryset.count()
        self.message_user(request, _("%d notifications marked as sent") % notif_count)

    @admin.action(description=_("Mark selected notifications as unsent"))
    def mark_as_unsent(self, request, queryset):
        queryset.update(is_sent=False)
        notif_count = queryset.count()
        self.message_user(request, _("%d notifications marked as unsent") % notif_count)

    @admin.action(description=_("Send selected notifications to configured webhooks"))
    def send_to_configured_webhooks(self, request, queryset):
        notifs_queued = 0
        for obj in queryset:
            obj: Notification
            if (
                obj.can_be_rendered
                and obj.relevant_webhooks().exists()
                and obj.send_to_configured_webhooks()
            ):
                notifs_queued += 1

        if notifs_queued:
            tasks.send_queued_messages_for_webhooks(
                Webhook.objects.filter(is_active=True)
            )

        self.message_user(
            request,
            _("Sent %(sent_count)d/%(selected_count)d generated messages.")
            % {"sent_count": notifs_queued, "selected_count": queryset.count()},
        )

    @admin.action(description=_("Process selected notifications for timerboard"))
    def add_or_remove_timer(self, request, queryset):
        notifications_count = 0
        ignored_count = 0
        for obj in queryset:
            if obj.add_or_remove_timer():
                notifications_count += 1
            else:
                ignored_count += 1

        first = (
            _("Added timers from %d notifications to timerboard.") % notifications_count
        )
        second = (
            _("Ignored %d notification(s), which has no relation to timers.")
            % ignored_count
        )
        if ignored_count:
            message = format_lazy("{first} {second}", first=first, second=second)
        else:
            message = first
        self.message_user(request, message)


@admin.register(Notification)
class NotificationAdmin(NotificationBaseAdmin):
    """Admin for notifications from ESI."""


@admin.register(GeneratedNotification)
class GeneratedNotificationAdmin(NotificationBaseAdmin):
    """Admin for notifications generated by this app."""


class OwnerCharacterAdminInline(admin.TabularInline):
    """Inline for the characters of an owner."""

    model = OwnerCharacter

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class DisabledCharactersFilter(admin.SimpleListFilter):
    """Filter owners by whether they have disabled characters."""

    title = _("has disabled characters")
    parameter_name = "has_disabled_characters"

    def lookups(self, request, model_admin):
        return (
            ("yes", _("yes")),
            ("no", _("no")),
        )

    def queryset(self, request, queryset):
        """Return the filtered queryset"""
        if self.value() == "yes":
            return queryset.annotate_characters_count().filter(
                characters_disabled_count__gt=0
            )
        if self.value() == "no":
            return queryset.annotate_characters_count().filter(
                characters_disabled_count=0
            )
        return queryset


class NpcCorporationFilter(admin.SimpleListFilter):
    """Filter owners by whether they are an NPC corporation."""

    title = _("is NPC corporation")
    parameter_name = "is_npc_corporation"

    def lookups(self, request, model_admin):
        return (
            ("yes", _("yes")),
            ("no", _("no")),
        )

    def queryset(self, request, queryset):
        """Return the filtered queryset"""
        if self.value() not in {"yes", "no"}:
            return queryset
        corporation_ids = queryset.values_list("pk", "corporation__corporation_id")
        npc_owner_pks = [
            pk
            for pk, corporation_id in corporation_ids
            if EveEntity.is_npc_id(corporation_id)
        ]
        if self.value() == "yes":
            return queryset.filter(pk__in=npc_owner_pks)
        return queryset.exclude(pk__in=npc_owner_pks)


@admin.register(Owner)
class OwnerAdmin(admin.ModelAdmin):
    """Admin for owners."""

    list_display = (
        "_corporation",
        "_alliance",
        "_characters",
        "_is_active",
        "_webhooks",
        "_has_default_pings_enabled",
        "_ping_groups",
        "_is_alliance_main",
        "_is_sync_ok",
    )
    list_filter = (
        "is_active",
        "is_up",
        DisabledCharactersFilter,
        NpcCorporationFilter,
        ("corporation__alliance", admin.RelatedOnlyFieldListFilter),
        "has_default_pings_enabled",
        "is_alliance_main",
    )
    ordering = ["corporation__corporation_name"]
    search_fields = ["corporation__corporation_name"]
    actions = (
        "update_all",
        "update_structures",
        "fetch_notifications",
        "deactivate_owners",
        "activate_owners",
        "reset_characters",
    )
    inlines = (OwnerCharacterAdminInline,)
    filter_horizontal = ("ping_groups", "webhooks")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "corporation",
                    "_structures_count",
                    "webhooks",
                    "is_alliance_main",
                    "are_pocos_public",
                    "has_default_pings_enabled",
                    "ping_groups",
                    "is_included_in_service_status",
                    "is_active",
                )
            },
        ),
        (
            _("Sync Status"),
            {
                "classes": ("collapse",),
                "fields": (
                    "_are_all_syncs_ok",
                    ("_structures_last_update_fresh", "structures_last_update_at"),
                    (
                        "_notifications_last_update_fresh",
                        "notifications_last_update_at",
                        "_avg_turnaround_time",
                    ),
                    ("_forwarding_last_update_fresh", "forwarding_last_update_at"),
                    ("_assets_last_update_fresh", "assets_last_update_at"),
                ),
            },
        ),
    )

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        """only show custom tags in dropdown"""
        if db_field.name == "webhooks":
            kwargs["queryset"] = Webhook.objects.filter(is_active=True)

        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return (
            qs.select_related("corporation", "corporation__alliance")
            .prefetch_related("ping_groups", "webhooks")
            .annotate_characters_count()
        )

    def get_form(self, *args, **kwargs):
        """Add help text to custom field."""
        help_texts = {
            "_avg_turnaround_time": (
                "For last "
                f"{app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_SHORT} | "
                f"{app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_MEDIUM} | "
                f"{app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_LONG} notifications"
            ),
            "_are_all_syncs_ok": (
                "True when all of the last successful syncs were within grace periods."
            ),
            "_structures_last_update_fresh": (
                f"True when last sync within {app_settings.STRUCTURES_STRUCTURE_SYNC_GRACE_MINUTES} minutes."
            ),
            "_notifications_last_update_fresh": (
                f"True when last sync within {app_settings.STRUCTURES_NOTIFICATION_SYNC_GRACE_MINUTES} minutes."
            ),
            "_forwarding_last_update_fresh": (
                f"True when last sync within {app_settings.STRUCTURES_NOTIFICATION_SYNC_GRACE_MINUTES} minutes."
            ),
            "_assets_last_update_fresh": (
                f"True when last sync within {app_settings.STRUCTURES_STRUCTURE_SYNC_GRACE_MINUTES} minutes."
            ),
        }
        kwargs.update({"help_texts": help_texts})
        return super().get_form(*args, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        if obj:  # editing an existing object
            return (
                *self.readonly_fields,
                "assets_last_update_at",
                "corporation",
                "forwarding_last_update_at",
                "notifications_last_update_at",
                "structures_last_update_at",
                "_avg_turnaround_time",
                "_are_all_syncs_ok",
                "_structures_last_update_fresh",
                "_notifications_last_update_fresh",
                "_forwarding_last_update_fresh",
                "_assets_last_update_fresh",
                "_structures_count",
            )
        return self.readonly_fields

    def has_add_permission(self, request):
        return False

    @admin.display(ordering="characters_enabled_count", description=_("characters"))
    def _characters(self, obj: Owner) -> str:
        enabled = obj.characters_enabled_count
        disabled = obj.characters_disabled_count
        if not disabled:
            return enabled
        return f"{enabled} ({disabled})"

    @admin.display(description=_("default pings"), boolean=True)
    def _has_default_pings_enabled(self, obj: Owner):
        return obj.has_default_pings_enabled

    @admin.display(description=_("ping groups"))
    def _ping_groups(self, obj: Owner):
        ping_groups = [ping_group.name for ping_group in obj.ping_groups.all()]
        return lines_sorted_html(ping_groups) if ping_groups else None

    @admin.display(
        ordering="corporation__corporation_name", description=_("corporation")
    )
    def _corporation(self, obj: Owner):
        return obj.corporation.corporation_name

    @admin.display(
        ordering="corporation__alliance__alliance_name", description=_("alliance")
    )
    def _alliance(self, obj: Owner):
        if obj.corporation.alliance:
            return obj.corporation.alliance.alliance_name
        return None

    @admin.display(description=_("webhooks"))
    def _webhooks(self, obj: Owner):
        names = [webhook.name for webhook in obj.webhooks.all()]
        if names:
            return lines_sorted_html(names)

        return format_html(
            '<span style="color: red">⚠ {}</span>',
            _(
                "Notifications can not be sent, "
                "because there is no webhook configured for this owner."
            ),
        )

    @admin.display(description=_("active"), boolean=True)
    def _is_active(self, obj: Owner):
        return obj.is_active

    @admin.display(description=_("alliance main"))
    def _is_alliance_main(self, obj: Owner):
        value = True if obj.is_alliance_main else None
        return admin_boolean_icon_html(value)

    @admin.display(description=_("services up"), boolean=True)
    def _is_sync_ok(self, obj: Owner):
        return obj.is_up if obj.is_active else None

    @admin.action(description=_("Activate selected owners"))
    def activate_owners(self, request, queryset):
        queryset.update(is_active=True)
        self.message_user(request, _("Activated %d owners") % queryset.count())

    @admin.action(description=_("Deactivate selected owner"))
    def deactivate_owners(self, request, queryset):
        queryset.update(is_active=False)
        self.message_user(request, _("Deactivated %d owners") % queryset.count())

    @admin.action(description=_("Reset disabled characters for selected owners"))
    def reset_characters(self, request, queryset):
        owner_pks = queryset.values_list("pk", flat=True)
        OwnerCharacter.objects.filter(
            owner__pk__in=list(owner_pks), is_enabled=False
        ).update(is_enabled=True, disabled_reason="", error_count=0)
        self.message_user(
            request, _("Characters have been reset for %d owners") % len(owner_pks)
        )

    @admin.action(description=_("Update all from EVE server for selected owners"))
    def update_all(self, request, queryset):
        for obj in queryset:
            tasks.update_all_for_owner.delay(obj.pk, user_pk=request.user.pk)  # type: ignore

            text = format_lazy(
                "{first} {second}",
                first=_("Started updating structures and notifications for %s.") % obj,
                second=_("You will receive a notification once it is completed."),
            )
            self.message_user(request, text)

    @admin.action(
        description=_("Update structures from EVE server for selected owners")
    )
    def update_structures(self, request, queryset):
        for obj in queryset:
            tasks.update_structures_for_owner.delay(obj.pk, user_pk=request.user.pk)  # type: ignore
            text = format_lazy(
                "{first} {second}",
                first=_("Started updating structures for %s.") % obj,
                second=_("You will receive a notification once it is completed."),
            )
            self.message_user(request, text)

    @admin.action(
        description=_("Fetch notifications from EVE server for selected owners")
    )
    def fetch_notifications(self, request, queryset):
        for obj in queryset:
            tasks.process_notifications_for_owner.delay(obj.pk, user_pk=request.user.pk)  # type: ignore
            text = format_lazy(
                "{first} {second}",
                first=_("Started fetching notifications for %s.") % obj,
                second=_("You will receive a notification once it is completed."),
            )
            self.message_user(request, text)

    @admin.display(description=_("all syncs OK"), boolean=True)
    def _are_all_syncs_ok(self, obj: Owner):
        return obj.are_all_syncs_ok

    @admin.display(description=_("avg. turnaround time"))
    def _avg_turnaround_time(self, obj: Owner) -> str:
        """Average time between timestamp of notifications an when they are received."""

        def my_format(value) -> str:
            return f"{value:,.0f}" if value else "-"

        max_short = app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_SHORT
        max_medium = app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_MEDIUM
        max_long = app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_LONG
        max_valid = app_settings.STRUCTURES_NOTIFICATION_TURNAROUND_MAX_VALID
        notifications = obj.notification_set.filter(created__isnull=False).order_by(
            "-timestamp"
        )
        data = [
            (rec[0] - rec[1]).total_seconds()
            for rec in notifications.values_list("created", "timestamp")
            if (rec[0] - rec[1]).total_seconds() < max_valid
        ]
        short = statistics.mean(data[:max_short]) if len(data) >= max_short else None
        medium = statistics.mean(data[:max_medium]) if len(data) >= max_medium else None
        long = statistics.mean(data[:max_long]) if len(data) >= max_long else None
        return f"{my_format(short)} | {my_format(medium)} | {my_format(long)}"

    @admin.display(description=_("structures update fresh"), boolean=True)
    def _structures_last_update_fresh(self, obj: Owner) -> bool:
        return obj.is_structure_sync_fresh

    @admin.display(description=_("notifications update fresh"), boolean=True)
    def _notifications_last_update_fresh(self, obj: Owner) -> bool:
        return obj.is_notification_sync_fresh

    @admin.display(description=_("forwarding update fresh"), boolean=True)
    def _forwarding_last_update_fresh(self, obj: Owner) -> bool:
        return obj.is_forwarding_sync_fresh

    @admin.display(description=_("assets update fresh"), boolean=True)
    def _assets_last_update_fresh(self, obj: Owner) -> bool:
        return obj.is_assets_sync_fresh

    @admin.display(description=_("structures Count"))
    def _structures_count(self, obj: Owner) -> int:
        return obj.structures.count()


@admin.register(StructureTag)
class StructureTagAdmin(admin.ModelAdmin):
    """Admin for structure tags."""

    list_display = (
        "name",
        "description",
        "order",
        "style",
        "is_default",
        "is_user_managed",
    )
    list_filter = ("is_default", "style", "is_user_managed")
    readonly_fields = ("is_user_managed",)

    def has_delete_permission(self, request, obj: StructureTag | None = None):
        return not (obj and not obj.is_user_managed)

    def has_change_permission(self, request, obj: StructureTag | None = None):
        return not (obj and not obj.is_user_managed)


class StructureServiceAdminInline(admin.TabularInline):
    """Inline for the services of a structure."""

    model = StructureService

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class StructureItemAdminInline(admin.TabularInline):
    """Inline for the items of a structure."""

    model = StructureItem

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class StructureStarbaseDetailAdminInline(admin.StackedInline):
    """Inline for the details of a starbase."""

    model = StarbaseDetail

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class StructurePocoDetailsAdminInline(admin.StackedInline):
    """Inline for the details of a customs office."""

    model = PocoDetails

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OwnerCorporationsFilter(admin.SimpleListFilter):
    """Custom filter to filter on corporations from owners only"""

    title = _("owner corporation")
    parameter_name = "owner_corporation_id__exact"

    def lookups(self, request, model_admin):
        qs = (
            EveCorporationInfo.objects.filter(structure_owner__isnull=False)
            .values("corporation_id", "corporation_name")
            .distinct()
            .order_by(Lower("corporation_name"))
        )
        return tuple((obj["corporation_id"], obj["corporation_name"]) for obj in qs)

    def queryset(self, request, queryset):
        if self.value() is None:
            return queryset.all()

        return queryset.filter(owner__corporation__corporation_id=self.value())


class OwnerAllianceFilter(admin.SimpleListFilter):
    """Custom filter to filter on alliances from owners only"""

    title = _("owner alliance")
    parameter_name = "owner_alliance_id__exact"

    def lookups(self, request, model_admin):
        qs = (
            EveAllianceInfo.objects.filter(
                evecorporationinfo__structure_owner__isnull=False
            )
            .values("alliance_id", "alliance_name")
            .distinct()
            .order_by(Lower("alliance_name"))
        )
        return tuple((obj["alliance_id"], obj["alliance_name"]) for obj in qs)

    def queryset(self, request, queryset):
        if self.value() is None:
            return queryset.all()

        return queryset.filter(owner__corporation__alliance__alliance_id=self.value())


class HasWebhooksListFilter(admin.SimpleListFilter):
    """Filter structures by whether they have their own webhooks."""

    title = _("has webhooks")
    parameter_name = "has_webhooks"

    def lookups(self, request, model_admin):
        return (
            ("y", _("yes")),
            ("n", _("no")),
        )

    def queryset(self, request, queryset):
        if self.value() == "y":
            return queryset.filter(webhooks__isnull=False)
        if self.value() == "n":
            return queryset.filter(webhooks__isnull=True)
        return None


@admin.register(Structure)
class StructureAdmin(admin.ModelAdmin):
    """Admin for structures."""

    show_full_result_count = True
    list_select_related = (
        "owner",
        "owner__corporation",
        "owner__corporation__alliance",
        "eve_solar_system",
        "eve_solar_system__eve_constellation__eve_region",
        "eve_type",
        "eve_type__eve_group",
        "eve_type__eve_group__eve_category",
        "eve_planet",
        "eve_moon",
    )
    search_fields = [
        "id",
        "name",
        "owner__corporation__corporation_name",
        "eve_solar_system__name",
    ]
    ordering = ["name"]
    list_display = (
        "_name",
        "_owner",
        "_location",
        "_type",
        "_power_mode",
        "_tags",
        "_webhooks",
    )
    list_filter = (
        ("eve_type__eve_group__eve_category", admin.RelatedOnlyFieldListFilter),
        OwnerCorporationsFilter,
        OwnerAllianceFilter,
        ("eve_solar_system", admin.RelatedOnlyFieldListFilter),
        (
            "eve_solar_system__eve_constellation__eve_region",
            admin.RelatedOnlyFieldListFilter,
        ),
        ("eve_type", admin.RelatedOnlyFieldListFilter),
        ("eve_type__eve_group", admin.RelatedOnlyFieldListFilter),
        ("tags", admin.RelatedOnlyFieldListFilter),
        HasWebhooksListFilter,
    )
    actions = ("add_default_tags", "remove_user_tags", "update_generated_tags")
    readonly_fields = tuple(
        obj.name
        for obj in Structure._meta.get_fields()
        if isinstance(obj, models.fields.Field) and obj.name not in ["tags", "webhooks"]
    )
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "owner",
                    "eve_solar_system",
                    "eve_type",
                    "tags",
                    "webhooks",
                )
            },
        ),
        (
            _("Status"),
            {
                "classes": ("collapse",),
                "fields": (
                    "state",
                    (
                        "state_timer_start",
                        "state_timer_end",
                    ),
                    "unanchors_at",
                    "fuel_expires_at",
                    "last_online_at",
                    "has_fitting",
                    "has_core",
                ),
            },
        ),
        (
            _("Reinforcement"),
            {
                "classes": ("collapse",),
                "fields": (
                    ("reinforce_hour",),
                    ("next_reinforce_hour", "next_reinforce_apply"),
                ),
            },
        ),
        (
            _("Position"),
            {
                "classes": ("collapse",),
                "fields": ("position_x", "position_y", "position_z"),
            },
        ),
        (
            None,
            {"fields": (("id", "last_updated_at"))},
        ),
    )
    filter_horizontal = ("tags", "webhooks")

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "tags":
            kwargs["queryset"] = StructureTag.objects.filter(is_user_managed=True)

        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_inlines(self, request, obj: Structure):
        if obj.is_upwell_structure:
            return (
                StructureServiceAdminInline,
                StructureItemAdminInline,
            )

        if obj.is_poco:
            return (StructurePocoDetailsAdminInline,)

        if obj.is_starbase:
            return (StructureStarbaseDetailAdminInline,)

        return []

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related("tags", "webhooks")

    def has_add_permission(self, request):
        return False

    @admin.display(ordering="name", description=_("name"))
    def _name(self, obj: Structure) -> str:
        if obj.name:
            return obj.name
        return obj.location_name

    @admin.display(
        ordering="owner__corporation__corporation_name", description=_("owner")
    )
    def _owner(self, obj: Structure) -> str:
        alliance = obj.owner.corporation.alliance
        return format_html(
            "{}<br>{}",
            obj.owner.corporation,
            alliance if alliance else "",
        )

    @admin.display(ordering="eve_solar_system__name", description=_("location"))
    def _location(self, obj: Structure) -> str:
        return format_html(
            "{}<br>{}",
            obj.location_name,
            obj.eve_solar_system.eve_constellation.eve_region,
        )

    @admin.display(ordering="eve_type__name", description=_("type"))
    def _type(self, obj: Structure):
        return format_html("{}<br>{}", obj.eve_type, obj.eve_type.eve_group)

    @admin.display(description=_("power mode"))
    def _power_mode(self, obj: Structure) -> str:
        return obj.get_power_mode_display()

    @admin.display(description=_("tags"))
    def _tags(self, obj: Structure) -> list:
        return sorted([tag.name for tag in obj.tags.all()])

    @admin.display(description=_("webhooks"))
    def _webhooks(self, obj: Structure):
        names = [webhook.name for webhook in obj.webhooks.all()]
        return lines_sorted_html(names) if names else None

    @admin.action(description=_("Add default tags to selected structures"))
    def add_default_tags(self, request, queryset):
        structure_count = 0
        tags = StructureTag.objects.filter(is_default=True)
        for structure in queryset:
            for tag in tags:
                structure.tags.add(tag)
            structure_count += 1
        tags_count = tags.count()
        self.message_user(
            request,
            _("Added %(tags_count)d default tags to %(structure_count)d structures")
            % {"tags_count": tags_count, "structure_count": structure_count},
        )

    @admin.action(description=_("Remove user tags for selected structures"))
    def remove_user_tags(self, request, queryset):
        structure_count = 0
        for structure in queryset:
            for tag in structure.tags.filter(is_user_managed=True):
                structure.tags.remove(tag)
            structure_count += 1
        self.message_user(
            request, _("Removed all user tags from %d structures") % structure_count
        )

    @admin.action(description=_("Update generated tags for selected structures"))
    def update_generated_tags(self, request, queryset):
        structure_count = 0
        for structure in queryset:
            structure.update_generated_tags(recreate_tags=True)
            structure_count += 1
        self.message_user(
            request, _("Updated all generated tags for %d structures") % structure_count
        )


class WebhookAdminForm(forms.ModelForm):
    """Form for webhooks, which also allows assigning owners."""

    owners = forms.ModelMultipleChoiceField(
        queryset=Owner.objects.order_by(Lower("corporation__corporation_name")),
        required=False,
        widget=FilteredSelectMultiple(verbose_name=_("Users"), is_stacked=False),
    )

    @override
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance and self.instance.pk:
            self.fields["owners"].initial = self.instance.owners.all()

    def save(self, commit=True):
        webhook: Webhook = super().save(commit=False)

        if commit:
            webhook.save()

        owners = self.cleaned_data["owners"]
        if webhook.pk:
            self._save_m2m_and_users(webhook, owners)
        else:
            self.save_m2m = functools.partial(
                self._save_m2m_and_users, webhook=webhook, owners=owners
            )

        return webhook

    def _save_m2m_and_users(self, webhook, owners):
        """Save m2m relations incl. users."""
        webhook.owners.set(owners)
        self._save_m2m()


@admin.register(Webhook)
class WebhookAdmin(admin.ModelAdmin):
    """Admin for webhooks."""

    form = WebhookAdminForm
    list_display = (
        "name",
        "_ping_groups",
        "_owners",
        "is_active",
        "_is_default",
        "_messages_in_queue",
    )
    list_filter = ("is_active",)
    ordering = ["name"]
    save_as = True
    actions = (
        "test_notification",
        "activate",
        "deactivate",
        "purge_messages",
        "send_messages",
    )
    filter_horizontal = ("ping_groups",)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "url",
                    "notes",
                    "owners",
                    "notification_types",
                    "ping_groups",
                    "is_active",
                    "is_default",
                ),
            },
        ),
        (
            _("Advanced Options"),
            {
                "classes": ("collapse",),
                "fields": (
                    "language_code",
                    "has_default_pings_enabled",
                    "webhook_type",
                ),
            },
        ),
    )

    def get_form(self, *args, **kwargs):
        form = super().get_form(*args, **kwargs)
        form.base_fields["notification_types"].choices = sorted(
            NotificationType.choices_enabled(), key=lambda k: k[1]
        )
        return form

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related(
            "ping_groups",
            "owners",
            "owners__corporation",
            Prefetch(
                "structures",
                queryset=Structure.objects.select_related(
                    "eve_solar_system",
                    "eve_type",
                    "eve_type__eve_group",
                    "owner",
                    "owner__corporation",
                ),
            ),
        )

    @admin.display(description=_("ping groups"))
    def _ping_groups(self, obj: Webhook):
        ping_groups = [ping_group.name for ping_group in obj.ping_groups.all()]
        return lines_sorted_html(ping_groups) if ping_groups else None

    @admin.display(description=_("enabled for owners or structures"))
    def _owners(self, obj: Webhook):
        configurations = [str(owner) for owner in obj.owners.all()]
        configurations += [
            f"{structure.owner}: {structure}" for structure in obj.structures.all()
        ]
        if not configurations:
            return format_html(
                '<b><span style="color: orange;">⚠ {}</span></b>',
                _("Please add this webhook to an owner or structure to enable it."),
            )
        return lines_sorted_html(configurations)

    @admin.display(description=_("is default"))
    def _is_default(self, obj: Webhook):
        value = True if obj.is_default else None
        return admin_boolean_icon_html(value)

    @admin.display(description=_("messages in queue"))
    def _messages_in_queue(self, obj: Webhook):
        return obj.queue_size()

    @admin.action(description=_("Send test notification to selected webhook"))
    def test_notification(self, request, queryset):
        for obj in queryset:
            tasks.send_test_notifications_to_webhook.delay(
                obj.pk, user_pk=request.user.pk
            )  # type: ignore
            text = format_lazy(
                "{first} {second}",
                first=_("Initiated sending test notification to webhook %s.") % obj,
                second=_("You will receive a notification once it is completed."),
            )
            self.message_user(request, text)

    @admin.action(description=_("Activate selected webhook"))
    def activate(self, request, queryset):
        for obj in queryset:
            obj.is_active = True
            obj.save()
            self.message_user(request, _("You have activated webhook %s") % obj)

    @admin.action(description=_("Deactivate selected webhook"))
    def deactivate(self, request, queryset):
        for obj in queryset:
            obj.is_active = False
            obj.save()
            self.message_user(request, _("You have de-activated webhook %s") % obj)

    @admin.action(description=_("Purge queued messages from selected webhooks"))
    def purge_messages(self, request, queryset):
        actions_count = 0
        killmails_deleted = 0
        for webhook in queryset:
            killmails_deleted += webhook.clear_queue()
            actions_count += 1
        self.message_user(
            request,
            _(
                "Purged queued messages for %(actions_count)s webhooks, "
                "deleting a total of %(killmails_deleted)s messages."
            )
            % {"actions_count": actions_count, "killmails_deleted": killmails_deleted},
        )

    @admin.action(description=_("Send queued messages from selected webhooks"))
    def send_messages(self, request, queryset):
        items_count = 0
        for webhook in queryset:
            tasks.send_messages_for_webhook.delay(webhook.pk)  # type: ignore
            items_count += 1

        self.message_user(
            request, _("Started sending queued messages for %d webhooks.") % items_count
        )
