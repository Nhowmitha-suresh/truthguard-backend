"""Fictional entity, organization, jurisdiction, and domain-fact pools partitioned cleanly by split.

Using disjoint organization/entity pools for `dev`, `validation`, and `test` guarantees
zero entity or template leakage across evaluation splits.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from benchmark.generator.config import SplitName


@dataclass(frozen=True)
class FictionalOrg:
    name: str
    short_code: str
    jurisdiction: str
    sector: str
    signatory: str
    counterparty: str
    authority_title: str


@dataclass(frozen=True)
class TopicFactTemplate:
    topic_key: str
    entity_noun: str
    attribute_name: str
    claim_type: str
    evidence_category: str
    clause_id: str
    unit: str
    base_value: int | str
    alt_value: int | str
    third_value: int | str
    alt_unit_equivalent: tuple[str, str] | None = None


_DEV_ORGS: tuple[FictionalOrg, ...] = (
    FictionalOrg(
        name="Northstar Maritime Logistics Corp.",
        short_code="NML",
        jurisdiction="Commonwealth of Nordmark",
        sector="Maritime Supply Chain",
        signatory="Elena Vance, Chief Compliance Officer",
        counterparty="Harborline Drydock Services Ltd.",
        authority_title="Nordmark Maritime Regulatory Board",
    ),
    FictionalOrg(
        name="Helios Grid Systems Inc.",
        short_code="HGS",
        jurisdiction="State of New Albion",
        sector="Energy Infrastructure",
        signatory="Marcus Thorne, VP Legal Affairs",
        counterparty="Solstice Turbine Maintenance LLC",
        authority_title="New Albion Energy Directorate",
    ),
    FictionalOrg(
        name="Borealis BioLabs Ltd.",
        short_code="BBL",
        jurisdiction="Republic of Cascadia",
        sector="Clinical Research",
        signatory="Dr. Priya Nair, General Counsel",
        counterparty="Cascade Cold-Chain Couriers Inc.",
        authority_title="Cascadia Health Oversight Authority",
    ),
    FictionalOrg(
        name="Vanguard Precision Engineering PLC",
        short_code="VPE",
        jurisdiction="Grand Duchy of Valoria",
        sector="Industrial Manufacturing",
        signatory="Henrik Lindqvist, Director of Procurement",
        counterparty="Ironworks Telemetry Systems Ltd.",
        authority_title="Valoria Commerce Standards Office",
    ),
)

_VAL_ORGS: tuple[FictionalOrg, ...] = (
    FictionalOrg(
        name="Kestrel AeroSystems Corp.",
        short_code="KAS",
        jurisdiction="Federation of Solis",
        sector="Avionics & Calibration",
        signatory="Nadia Al-Mansoor, Corporate Secretary",
        counterparty="Meridian Avionics Calibration Inc.",
        authority_title="Solis Aviation Standards Council",
    ),
    FictionalOrg(
        name="Tamarind Agrotech Holdings Ltd.",
        short_code="TAH",
        jurisdiction="Province of Veridia",
        sector="Agricultural Logistics",
        signatory="Tomasz Kowalski, Head of Risk",
        counterparty="Greenbelt Grain Silos LLC",
        authority_title="Veridia Agricultural Ministry",
    ),
)

_TEST_ORGS: tuple[FictionalOrg, ...] = (
    FictionalOrg(
        name="Caledonia Quantum Networks PLC",
        short_code="CQN",
        jurisdiction="Highland Free Commonwealth",
        sector="Optical Telecommunications",
        signatory="Fiona MacLeod, Chief Legal Officer",
        counterparty="Thistle Fiber Optic Trenching Ltd.",
        authority_title="Highland Telecom Commission",
    ),
    FictionalOrg(
        name="Oakhaven Municipal Transit Corp.",
        short_code="OMT",
        jurisdiction="Canton of Aurelia",
        sector="Public Mobility",
        signatory="Gabriel Morales, Procurement Counsel",
        counterparty="Silverline Coachworks Inc.",
        authority_title="Aurelia Transport Safety Directorate",
    ),
)

_TOPIC_TEMPLATES: tuple[TopicFactTemplate, ...] = (
    TopicFactTemplate(
        topic_key="payment_period",
        entity_noun="Vendor invoices",
        attribute_name="payment period",
        claim_type="OBLIGATION",
        evidence_category="CONTRACTUAL_OBLIGATION",
        clause_id="Clause 4.1",
        unit="days",
        base_value=30,
        alt_value=45,
        third_value=60,
        alt_unit_equivalent=("weeks", "4"),
    ),
    TopicFactTemplate(
        topic_key="annual_leave",
        entity_noun="Full-time employees",
        attribute_name="annual leave",
        claim_type="ENTITLEMENT",
        evidence_category="POLICY_STATEMENT",
        clause_id="Section 2.3",
        unit="days",
        base_value=20,
        alt_value=28,
        third_value=25,
        alt_unit_equivalent=("hours", "160"),
    ),
    TopicFactTemplate(
        topic_key="security_training",
        entity_noun="Personnel",
        attribute_name="security training window",
        claim_type="DEADLINE",
        evidence_category="COMPLIANCE_REQUIREMENT",
        clause_id="Section 5.2",
        unit="days",
        base_value=30,
        alt_value=45,
        third_value=14,
    ),
    TopicFactTemplate(
        topic_key="data_retention",
        entity_noun="Audit records",
        attribute_name="retention duration",
        claim_type="OBLIGATION",
        evidence_category="COMPLIANCE_REQUIREMENT",
        clause_id="Section 6.1",
        unit="months",
        base_value=36,
        alt_value=60,
        third_value=84,
        alt_unit_equivalent=("years", "3"),
    ),
    TopicFactTemplate(
        topic_key="travel_reimbursement",
        entity_noun="Employees",
        attribute_name="daily meal cap",
        claim_type="FINANCIAL",
        evidence_category="FINANCIAL_STATEMENT",
        clause_id="Clause 3.4",
        unit="USD",
        base_value=75,
        alt_value=120,
        third_value=95,
    ),
    TopicFactTemplate(
        topic_key="notice_period",
        entity_noun="Contracting parties",
        attribute_name="termination notice",
        claim_type="DEADLINE",
        evidence_category="CONTRACTUAL_OBLIGATION",
        clause_id="Clause 9.1",
        unit="days",
        base_value=60,
        alt_value=90,
        third_value=30,
    ),
)

_DEPARTMENTS: tuple[str, ...] = (
    "Engineering",
    "Finance",
    "Compliance",
    "Procurement",
    "Operations",
    "Security",
)


def pick_org(split: SplitName, rng: random.Random) -> FictionalOrg:
    if split == SplitName.DEV:
        return rng.choice(_DEV_ORGS)
    if split == SplitName.VALIDATION:
        return rng.choice(_VAL_ORGS)
    return rng.choice(_TEST_ORGS)


def pick_topic(rng: random.Random) -> TopicFactTemplate:
    return rng.choice(_TOPIC_TEMPLATES)


def pick_department(rng: random.Random) -> str:
    return rng.choice(_DEPARTMENTS)


def other_topic(exclude_key: str, rng: random.Random) -> TopicFactTemplate:
    choices = [t for t in _TOPIC_TEMPLATES if t.topic_key != exclude_key]
    return rng.choice(choices)
