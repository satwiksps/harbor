"""WooCommerce, through its own REST API."""

from reeve.stores.toolbox import Toolbox
from reeve.stores.woocommerce import coupons, customers, orders, products
from reeve.stores.woocommerce.client import WooCommerce

tools = Toolbox.joining(products.tools, orders.tools, coupons.tools, customers.tools)

__all__ = ["WooCommerce", "tools"]
