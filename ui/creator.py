"""Streamlit editor for the synthetic document. Its only output is a downloadable PDF."""

from datetime import date
from decimal import Decimal
from html import escape
from secrets import randbelow

import streamlit as st

from invoice_lens.documents import DocumentError
from invoice_lens.domain import PurchaseOrder
from invoice_lens.generator import DEMO_RATE, Action, Draft, LineEdit, create_draft
from invoice_lens.invoice_pdf import invoice_pdf
from invoice_lens.normalization import Locale
from invoice_lens.orders import order_total

from .demo import CREATE, heading, money, scan_engine


def _reset(order: PurchaseOrder) -> None:
    st.session_state.draft_source = order
    st.session_state.wrong_vat = False
    st.session_state.wrong_total = False
    for i, line in enumerate(order.lines):
        qty = line.quantity
        st.session_state[f"quantity_{i}"] = str(int(qty) if qty == int(qty) else qty)
        st.session_state[f"price_{i}"] = str(line.unit_price_net)
        st.session_state[f"action_{i}"] = "Include"


def _items(order: PurchaseOrder, language: Locale) -> list[LineEdit]:
    label, reset = st.columns([2, 1], vertical_alignment="center")
    label.html('<h2 class="panel-title">Invoice items</h2>')
    reset.button(
        "Reset to order",
        on_click=_reset,
        args=(order,),
        key="reset",
        width="stretch",
        icon=":material/restart_alt:",
    )
    edits = []
    actions: list[Action] = ["Include", "Duplicate", "Omit"]
    sizes = [2.35, 1, 1.25, 1.55]
    with st.container(key="item_head"):
        cols = st.columns(sizes)
        for col, field in zip(
            cols, ("Product · ordered", "Quantity", "Unit price", "On invoice"), strict=True
        ):
            col.caption(field)
    for i, item in enumerate(order.lines):
        with st.container(key=f"item_row_{i}"):
            product, quantity, price, action = st.columns(sizes, vertical_alignment="center")
            mode = action.selectbox(
                f"On invoice · {item.sku}",
                actions,
                key=f"action_{i}",
                persist_state="session",
            )
            name = item.description_en if language == "en" else item.description_de
            product.html(f"""
                <div class="product"><b>{escape(name)}</b>
                <span>{escape(item.sku)} · {item.quantity} ×
                {money(item.unit_price_net, order.currency)}</span></div>
            """)
            qty = quantity.text_input(
                f"Quantity · {item.sku}",
                key=f"quantity_{i}",
                disabled=mode == "Omit",
                max_chars=8,
                persist_state="session",
            )
            unit = price.text_input(
                f"Unit price · {item.sku}",
                key=f"price_{i}",
                disabled=mode == "Omit",
                max_chars=16,
                persist_state="session",
            )
            edits.append(LineEdit(qty, unit, mode))
    st.caption(
        "Use whole quantities and prices with up to two decimals. Both 12.95 and 12,95 work."
    )
    return edits


def _summary(draft: Draft, order: PurchaseOrder) -> None:
    change = draft.net - order_total(order)

    def cash(amount: Decimal) -> str:
        return money(amount, order.currency)

    delta = ("+" if change > 0 else "−" if change < 0 else "") + cash(abs(change))
    st.html(f"""
        <div class="bill">
          <div>Invoice net <b>{cash(draft.net)}</b></div>
          <div>VAT ({DEMO_RATE}%) <b>{cash(draft.vat)}</b></div>
          <div class="gross">Printed total <b>{cash(draft.gross)}</b></div>
          <div class="delta">Net change from order <b>{delta}</b></div>
        </div>
    """)


def create_invoice(order: PurchaseOrder, *, public: bool = False) -> tuple[str, bytes] | None:
    if st.session_state.get("draft_source") != order:
        _reset(order)
    heading(
        CREATE,
        f"Start from {order.po_number} · {order.supplier_id} · "
        f"{money(order_total(order), order.currency)} net. Change the bill to test the checks.",
    )
    left, right = st.columns([1.9, 1], gap="medium")
    with right.container(key="settings", border=True):
        st.html('<h2 class="panel-title">Document</h2>')
        language: Locale = (
            "de"
            if st.segmented_control(
                "Invoice language",
                ["English", "German"],
                default="English",
                required=True,
                key="language",
                width="stretch",
                persist_state="session",
            )
            == "German"
            else "en"
        )
        scan = (
            st.segmented_control(
                "PDF format",
                ["Digital PDF", "Image-only scan"],
                default="Digital PDF",
                required=True,
                key="format",
                width="stretch",
                persist_state="session",
            )
            == "Image-only scan"
        )
        if scan:
            scan_engine(public=public)
            st.caption("The scan has no text layer. Review will run OCR and may take a moment.")
        summary = st.container()
    with left.container(key="items", border=True):
        edits = _items(order, language)
        st.divider()
        st.html('<h2 class="panel-title">Optional errors</h2>')
        vat, gross = st.columns(2)
        extra = money(Decimal("1.00"), order.currency)
        wrong_vat = vat.checkbox(
            f"Increase VAT by {extra}",
            key="wrong_vat",
            persist_state="session",
            help="The printed total includes the extra VAT.",
        )
        wrong_total = gross.checkbox(
            f"Increase total by {extra}",
            key="wrong_total",
            persist_state="session",
            help="Add an extra amount to the printed total only.",
        )
    with summary:
        try:
            draft = create_draft(
                order,
                edits,
                language=language,
                incorrect_vat=wrong_vat,
                incorrect_gross=wrong_total,
            )
        except ValueError as exc:
            st.error(str(exc))
            return None
        _summary(draft, order)
        if st.button(
            "Generate & reconcile",
            type="primary",
            key="generate",
            width="stretch",
            icon=":material/arrow_forward:",
            icon_position="right",
        ):
            number = f"DEMO-{randbelow(1_000_000):06d}"
            try:
                pdf = invoice_pdf(draft, number=number, issued=date.today(), scan=scan)
            except (DocumentError, ValueError) as exc:
                st.error(str(exc))
                return None
            return f"{number}.pdf", pdf
        st.caption(
            "Review reads only the new PDF. Each run replaces your previous generated "
            "document and its corrections in this session."
        )
    return None
