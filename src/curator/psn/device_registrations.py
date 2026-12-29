from __future__ import annotations

from dataclasses import replace

from curator.psn.models import AccountDevice


def collapse_by_device_id(devices: list[AccountDevice]) -> list[AccountDevice]:
    collapsed: dict[str, AccountDevice] = {}
    unidentified: list[AccountDevice] = []
    order: list[str] = []

    for device in devices:
        if not device.device_id:
            unidentified.append(device)
            continue
        existing = collapsed.get(device.device_id)
        if existing is None:
            collapsed[device.device_id] = device
            order.append(device.device_id)
            continue
        collapsed[device.device_id] = _merge_registrations(existing, device)

    return [collapsed[device_id] for device_id in order] + unidentified


def _merge_registrations(existing: AccountDevice, candidate: AccountDevice) -> AccountDevice:
    winner, loser = (candidate, existing) if _activated_later(candidate, existing) else (existing, candidate)
    if winner.device_name:
        return winner
    return replace(winner, device_name=loser.device_name) if loser.device_name else winner


def _activated_later(candidate: AccountDevice, existing: AccountDevice) -> bool:
    if candidate.activation_date is None:
        return False
    return existing.activation_date is None or candidate.activation_date > existing.activation_date
