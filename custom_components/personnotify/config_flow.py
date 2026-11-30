"""Config flow for personnotify."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import CONF_AUTO_TARGETS, CONF_TARGETS, DOMAIN, NOTIFY_DOMAIN
from .helpers import linked_persons, person_user_id


class PersonNotifyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up personnotify. There is only ever one entry."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="Person notify", data={}, options={CONF_AUTO_TARGETS: True}
            )
        return self.async_show_form(step_id="user")

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title="Person notify", data={}, options={CONF_AUTO_TARGETS: True}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PersonNotifyOptionsFlow:
        return PersonNotifyOptionsFlow()


class PersonNotifyOptionsFlow(OptionsFlowWithReload):
    """Pick extra notify targets per person."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        options = self.config_entry.options
        targets: dict[str, list[str]] = options.get(CONF_TARGETS, {})
        persons = linked_persons(self.hass)

        if user_input is not None:
            new_targets = dict(targets)
            for person in persons:
                new_targets[person_user_id(person)] = user_input.get(
                    person.entity_id, []
                )
            return self.async_create_entry(
                data={
                    **options,
                    CONF_AUTO_TARGETS: user_input[CONF_AUTO_TARGETS],
                    CONF_TARGETS: new_targets,
                }
            )

        own_entities = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=NOTIFY_DOMAIN, multiple=True)
        )
        schema: dict[Any, Any] = {
            vol.Required(
                CONF_AUTO_TARGETS, default=options.get(CONF_AUTO_TARGETS, True)
            ): selector.BooleanSelector(),
        }
        for person in persons:
            schema[
                vol.Optional(
                    person.entity_id,
                    default=targets.get(person_user_id(person), []),
                )
            ] = own_entities

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "persons": ", ".join(f"{p.entity_id} = {p.name}" for p in persons)
                or "-"
            },
        )
