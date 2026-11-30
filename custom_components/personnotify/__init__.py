"""The personnotify integration."""

from __future__ import annotations

import logging

from hawhodid import WhoDid

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN, HomeAssistant, ServiceCall
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_USER_ID,
    CONF_AUTO_TARGETS,
    CONF_TARGETS,
    DOMAIN,
    GROUP_DOMAIN,
    NOTIFY_DOMAIN,
)

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

_PLATFORMS: list[Platform] = [Platform.NOTIFY]

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    _LOGGER.info(f"The {__name__} component is ready!")

    # Start tracking event contexts now so automation-triggered calls can be
    # traced back to a user from the first call on.
    WhoDid(hass=hass)

    # `personnotify:` in configuration.yaml still works for now: it sets up
    # the config entry, and a repair issue asks to remove it from YAML.
    if DOMAIN in config:
        _LOGGER.warning(
            "Setting up personnotify in configuration.yaml is deprecated and will "
            "be removed in a future version. It has been imported into a config "
            "entry; remove `personnotify:` from configuration.yaml"
        )
        ir.async_create_issue(
            hass,
            HOMEASSISTANT_DOMAIN,
            f"deprecated_yaml_{DOMAIN}",
            is_fixable=False,
            issue_domain=DOMAIN,
            severity=ir.IssueSeverity.WARNING,
            translation_key="deprecated_yaml",
            translation_placeholders={
                "domain": DOMAIN,
                "integration_title": "Person notify",
            },
        )
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data={}
            )
        )

    async def handle_send_message_dynamic(call: ServiceCall):
        whodidInstance = WhoDid(hass=call.hass)

        userid = await whodidInstance.getUserId(context=call.context)

        if userid is None:
            return

        entity_id = er.async_get(call.hass).async_get_entity_id(
            NOTIFY_DOMAIN, DOMAIN, userid
        )
        if entity_id is None:
            _LOGGER.debug(f"No notify entity for user_id {userid}")
            return

        _LOGGER.debug(f"Notify user with user_id {userid}")

        await call.hass.services.async_call(
            domain=NOTIFY_DOMAIN,
            service="send_message",
            target={"entity_id": entity_id},
            service_data={"message": call.data["message"]},
            context=call.context,
        )

    hass.services.async_register(
        DOMAIN, "sendmessagedynamic", handle_send_message_dynamic
    )

    return True


async def _async_migrate_groups(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Replace notify groups created by older versions with our own entities.

    The members of each group are kept as targets of the person's entity, and
    the group's entity id is handed over so automations keep working.
    """
    groups = [
        group
        for group in hass.config_entries.async_entries(GROUP_DOMAIN)
        if group.source == DOMAIN
    ]
    if not groups:
        return

    ent_reg = er.async_get(hass)
    targets: dict[str, list[str]] = {
        user_id: list(entity_ids)
        for user_id, entity_ids in entry.options.get(CONF_TARGETS, {}).items()
    }
    entity_ids: dict[str, str] = {}

    for group in groups:
        user_id = group.data.get(ATTR_USER_ID)
        if user_id is None:
            continue
        members = targets.setdefault(user_id, [])
        members += [e for e in group.options.get("entities", []) if e not in members]
        for entity in er.async_entries_for_config_entry(ent_reg, group.entry_id):
            if entity.domain == NOTIFY_DOMAIN:
                entity_ids[user_id] = entity.entity_id

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_TARGETS: targets}
    )

    for group in groups:
        _LOGGER.info(f"Replacing notify group {group.title} with a personnotify entity")
        await hass.config_entries.async_remove(group.entry_id)

    for user_id, entity_id in entity_ids.items():
        if ent_reg.async_get_entity_id(NOTIFY_DOMAIN, DOMAIN, user_id) is None:
            ent_reg.async_get_or_create(
                NOTIFY_DOMAIN,
                DOMAIN,
                user_id,
                config_entry=entry,
                suggested_object_id=entity_id.split(".", 1)[1],
            )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if CONF_AUTO_TARGETS not in entry.options:
        hass.config_entries.async_update_entry(
            entry, options={CONF_AUTO_TARGETS: True, **entry.options}
        )

    await _async_migrate_groups(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
