"""Navigation and read-only views for the synthetic workspace."""

from decimal import Decimal
from html import escape
from pathlib import Path

import streamlit as st

from invoice_lens.domain import PurchaseOrder
from invoice_lens.orders import order_total
from invoice_lens.validation import cents

ASSETS = Path(__file__).parent
REVIEW = "Invoice review"
CREATE = "Create invoice"
ORDER = "Purchase order"
ABOUT = "About & benchmarks"


def navigate(view: str) -> None:
    st.session_state.view = view


def navigation() -> str:
    st.html(ASSETS / "shell.css")
    title, menu = st.columns([1, 2], vertical_alignment="center")
    with title:
        st.html(ASSETS / "brand.html")
    with menu:
        st.session_state.setdefault("view", REVIEW)
        view = st.segmented_control(
            "Workspace",
            [REVIEW, CREATE, ORDER, ABOUT],
            required=True,
            key="view",
            label_visibility="collapsed",
            width="stretch",
        )
    return str(view)


def heading(title: str, subtitle: str) -> None:
    st.html(f'<div class="page-title"><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div>')


def scan_engine(*, public: bool = False) -> str:
    if public:
        st.html('<div class="scan-engine">Scan engine<strong>Tesseract 5 · EN + DE</strong></div>')
        return "Tesseract"
    return st.selectbox(
        "Scan engine", ["PaddleOCR", "Tesseract"], key="engine", persist_state="session"
    )


def money(amount: Decimal, currency: str) -> str:
    symbol = {"EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
    places = max(2, -int(amount.as_tuple().exponent))
    return f"{symbol}{amount:,.{places}f}"


def reference_order(orders: tuple[PurchaseOrder, ...]) -> PurchaseOrder:
    if len(orders) == 1:
        return orders[0]
    by_number = {order.po_number: order for order in orders}
    selected = st.selectbox(
        "Reference order", list(by_number), key="reference", persist_state="session"
    )
    return by_number[selected]


def show_order(order: PurchaseOrder, csv: bytes) -> None:
    title, download, create = st.columns([3, 1, 1], vertical_alignment="center")
    with title:
        heading(
            ORDER, "The original order used for reconciliation. Invoice edits leave it unchanged."
        )
    download.download_button(
        "Download CSV",
        csv,
        "purchase_orders.csv",
        "text/csv",
        icon=":material/download:",
        help="Download the complete purchase_orders.csv file, including all orders.",
        on_click="ignore",
        width="stretch",
    )
    create.button(
        CREATE,
        on_click=navigate,
        args=(CREATE,),
        type="primary",
        width="stretch",
        icon=":material/add:",
    )

    rows = []
    for line in order.lines:
        amount = cents(line.quantity * line.unit_price_net)
        price = money(line.unit_price_net, order.currency)
        rows.append(f"""
            <tr><td data-label="SKU"><code>{escape(line.sku)}</code></td>
            <td data-label="Product · EN">{escape(line.description_en)}</td>
            <td data-label="Produkt · DE">{escape(line.description_de)}</td>
            <td data-label="Quantity" class="num">{line.quantity}</td>
            <td data-label="Unit price" class="num">{price}</td>
            <td data-label="Line net" class="num">{money(amount, order.currency)}</td></tr>
        """)
    total = money(order_total(order), order.currency)
    st.html(f"""
        <article class="sheet">
          <div class="facts">
            <div><small>Order number</small><strong>{escape(order.po_number)}</strong></div>
            <div><small>Supplier ID</small><strong>{escape(order.supplier_id)}</strong></div>
            <div><small>Currency</small><strong>{order.currency}</strong></div>
            <div><small>Order net</small><strong>{total}</strong></div>
          </div>
          <div class="table-wrap" tabindex="0">
            <table class="products" aria-label="Ordered products">
              <thead><tr><th>SKU</th><th>Product · EN</th><th>Produkt · DE</th>
              <th class="num">Quantity</th><th class="num">Unit price, net</th>
              <th class="num">Line net</th></tr></thead>
              <tbody>{"".join(rows)}</tbody>
              <tfoot><tr><td colspan="5">Total before VAT</td>
              <td class="num">{total}</td></tr></tfoot>
            </table>
          </div>
          <p class="footnote">Source <b>purchase_orders.csv</b> · Line net is quantity × unit
          price, rounded to cents. Order net is the sum of those amounts.</p>
        </article>
    """)
