# Inventory adjustments

In Odoo 18.0, the Physical Inventory screen displays the quantity recorded in the system and the quantity counted in the warehouse. When they differ, enter the actual physical count in the Counted Quantity field on the product line. Odoo calculates the difference when the line is saved.

Applying the adjustment updates the recorded stock and creates a stock move in the history. If stock moved after the physical count, Odoo asks for confirmation before applying the adjustment because the recorded quantity may have changed in the meantime.
