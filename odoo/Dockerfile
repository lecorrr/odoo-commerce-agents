# Odoo with our modules, the shop's data and the script that puts one into the other.
# Built from the root of the repository: docker build -f odoo/Dockerfile .
FROM odoo:20.0-20261215
COPY odoo/odoo.conf /etc/odoo/odoo.conf
# Not into /mnt/extra-addons: that is a volume of the base image, and Compose would hand its old
# contents over to the containers of a new version.
COPY odoo/addons /opt/shop/addons
COPY odoo/setup.sh odoo/setup.py demo/shop.toml /opt/shop/
COPY knowledge /opt/shop/knowledge
