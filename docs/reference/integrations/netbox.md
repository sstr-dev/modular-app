# NetBox

[Documentation](../../README.md) · [Integrations](README.md) · [Assets](../../guide/assets.md)

Link assets to NetBox devices and virtual machines and import their master data.

When NetBox is configured (**App settings → NetBox** or `NETBOX_*`), assets
and services can be linked to NetBox **devices**, **virtual machines** and
**services**. NetBox stays the source for cabling, IPAM and racks; nothing is
written back.

- **Import sites & manufacturers…** (in the *From NetBox* dialog of the
  asset list) opens a choice of what to take over:
  - **Locations**: NetBox sites, nested locations and racks with their path
    (e.g. *Home / Office / Wall / RACK-01*) and device count. Preselected are
    those with devices that do not exist here; *Only with devices* hides
    empty rooms. Choosing a nested one also creates its parents. Racks get
    the kind *rack*, sites *site*.
  - **Manufacturers** with their use in NetBox: devices, installed
    components (modules and inventory items such as disks, CPUs, memory,
    power supplies) and types in the device type catalog. A NetBox with the
    community device type library lists hundreds of manufacturers that are
    only in the catalog; *Show* filters by use (devices or components by
    default, devices only, components only, or all) and a search narrows
    the list. Preselected are the used ones not here yet; existing companies
    without the manufacturer role get it.
  - *Hide what exists here already* hides entries that need nothing.
    Existing entries are never changed otherwise. Run it before creating
    assets so they get their location and manufacturer.
- **From NetBox** in the asset list: tick devices or VMs (or *Select all not
  linked*) and create them in one go. Each gets the name, serial number and
  asset tag; the location from its site / location / rack when a matching
  local location exists (or the location chosen in the dialog); manufacturer
  and model (created when missing, the model under the chosen asset type);
  VMs also the host name; platform and IP in the notes. An **asset type** is
  suggested per object from its role, model or platform, e.g. *Server* for a
  storage device, *Network device* for a switch, and for VMs whose role or
  platform mentions LXC or container a type named *Container* (create one,
  category *virtual*, to keep containers apart from VMs); it can be changed
  per row. Objects that fail are listed with the reason; the others are
  created.
- **From NetBox** in the service list: create technical services from NetBox
  services (protocol and ports in the description). Each *runs on* its device
  or VM when that is linked to an asset; otherwise a note says the host is
  not linked (link it and add the relation, or create the host asset first).
- **Dependencies → Linked objects → Link from NetBox** on an asset (devices,
  VMs) or in the service details (NetBox services): link one existing object.
- The link shows role, manufacturer and model, platform, serial number, site
  and rack (or cluster), primary IP and status, and opens the object in
  NetBox. The state is read again whenever the links are shown; if NetBox is
  unreachable the last state stays. A deleted object is marked *deleted* and
  noted in the asset's history.

Other inventories (Hetzner, Proxmox) are planned the same way.

