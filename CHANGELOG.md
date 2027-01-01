# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/), versionado [SemVer](https://semver.org/lang/es/).

Cada release la genera automáticamente [release-please](https://github.com/googleapis/release-please) (`.github/workflows/release.yml`) a partir de los mensajes de commit en `master`, que siguen [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/). No se edita a mano: lo que deba aparecer aquí se describe en el título del PR (`feat: …`, `fix: …`), que con *Squash and merge* es el mensaje del commit.

## [0.32.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.31.0...v0.32.0) (2027-01-01)


### Agregado

* **demo:** portafolio de muestra con tres obras y borrado seguro ([#260](https://github.com/PMAPP-Org/SUNO_server/issues/260)) ([b00bdb0](https://github.com/PMAPP-Org/SUNO_server/commit/b00bdb0d171c2d9dd99a916531454292ec811b99))
* **web:** «Por atender» en la Ficha de la obra y la campana (páginas E5) ([#275](https://github.com/PMAPP-Org/SUNO_server/issues/275)) ([b32f094](https://github.com/PMAPP-Org/SUNO_server/commit/b32f09481e7544937864a30b8c9f11918875d1f3))
* **web:** configuración en dos niveles ([#265](https://github.com/PMAPP-Org/SUNO_server/issues/265)) ([556c308](https://github.com/PMAPP-Org/SUNO_server/commit/556c3081ac7a271255e6f54901d9571df3ca3f5c))
* **web:** curva de avance físico como pestaña del Cronograma (páginas E4) ([#274](https://github.com/PMAPP-Org/SUNO_server/issues/274)) ([7ab02cf](https://github.com/PMAPP-Org/SUNO_server/commit/7ab02cfb0e6b4f71a3b2b779bf0f60734f2820cc))
* **web:** detalle de Control en bloques — Cronograma, Costo y Estimado al terminar (páginas E3c) ([#276](https://github.com/PMAPP-Org/SUNO_server/issues/276)) ([fb8c112](https://github.com/PMAPP-Org/SUNO_server/commit/fb8c112029c55cc5e9af68874b2050f7bd35b359))
* **web:** enlaces en petróleo, barra superior sin traslape y cifras abreviadas (páginas E1) ([#270](https://github.com/PMAPP-Org/SUNO_server/issues/270)) ([77b5eff](https://github.com/PMAPP-Org/SUNO_server/commit/77b5eff6d6c13fd8bfd689dadcd2a533691c2551))
* **web:** menú en cinco módulos de obra y una sola fila de pestañas por página (páginas E2) ([#271](https://github.com/PMAPP-Org/SUNO_server/issues/271)) ([633e81b](https://github.com/PMAPP-Org/SUNO_server/commit/633e81bcd32835cf2815bd00afed7a6cd1ed4f04))
* **web:** menú lateral por áreas y herramientas de obra en primer nivel ([#266](https://github.com/PMAPP-Org/SUNO_server/issues/266)) ([b82ea5c](https://github.com/PMAPP-Org/SUNO_server/commit/b82ea5ce7e8e41778591bd589dc684feeb06662a))
* **web:** reglas de cifras en las tablas — totales en millones y detalle sin centavos (páginas E3b) ([#273](https://github.com/PMAPP-Org/SUNO_server/issues/273)) ([f0f3c9b](https://github.com/PMAPP-Org/SUNO_server/commit/f0f3c9bc9d765b4a11291b9465a981bd8d243c54))
* **web:** resumen arriba, una franja de avisos y la marca ⚠ en el dato (páginas E3) ([#272](https://github.com/PMAPP-Org/SUNO_server/issues/272)) ([9f92478](https://github.com/PMAPP-Org/SUNO_server/commit/9f92478198cf18efc13a874cd1f091dbf47aa363))
* **web:** selector global de proyecto en la barra superior ([#264](https://github.com/PMAPP-Org/SUNO_server/issues/264)) ([104c864](https://github.com/PMAPP-Org/SUNO_server/commit/104c864827b2347e79b70c4d5766b89c419271c6))
* **web:** tablas anchas con scroll propio y Gantt en dos paneles (ADR-0064) ([#278](https://github.com/PMAPP-Org/SUNO_server/issues/278)) ([5e5af16](https://github.com/PMAPP-Org/SUNO_server/commit/5e5af1642887d6798923c7f55d36189ed63604d8))
* **web:** un solo selector de obra, en la barra superior, y la última obra abre las herramientas ([#268](https://github.com/PMAPP-Org/SUNO_server/issues/268)) ([2b2c09c](https://github.com/PMAPP-Org/SUNO_server/commit/2b2c09c8acb387d08d735e3f948124651f903f47))


### Corregido

* **web:** a la configuración solo se entra por ⚙ Configuración ([#269](https://github.com/PMAPP-Org/SUNO_server/issues/269)) ([990bf18](https://github.com/PMAPP-Org/SUNO_server/commit/990bf182e9c7b1102d5626b34926d01f79b1b0a1))
* **web:** configuración solo para quien puede cambiar algo y una sola obra abre la suya ([#267](https://github.com/PMAPP-Org/SUNO_server/issues/267)) ([cc04fd8](https://github.com/PMAPP-Org/SUNO_server/commit/cc04fd85e3670130ba6d768ec7101d5b4734f8ba))
* **web:** estados de la matriz en términos técnicos — Conciliado, Sobreasignado, Asignación parcial ([#277](https://github.com/PMAPP-Org/SUNO_server/issues/277)) ([f4cf624](https://github.com/PMAPP-Org/SUNO_server/commit/f4cf624ced4fa37b2da80a3c5b7b49fe97fd40be))

## [0.31.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.30.0...v0.31.0) (2026-12-28)


### Agregado

* **web:** portada de servicios y rediseño de la plataforma ([#255](https://github.com/PMAPP-Org/SUNO_server/issues/255)) ([283a3a6](https://github.com/PMAPP-Org/SUNO_server/commit/283a3a602edcb8f26eaaff305d596f358871c87b))


### Corregido

* **infra:** la prueba de segregación conecta por IP y el runbook usa las rutas del VPS ([#259](https://github.com/PMAPP-Org/SUNO_server/issues/259)) ([c63de3c](https://github.com/PMAPP-Org/SUNO_server/commit/c63de3cbc4592acfd49aa104cfefeaf835dfa6be))
* **inventario:** el mapa de acopios dibuja los lugares con gis-map.js ([#258](https://github.com/PMAPP-Org/SUNO_server/issues/258)) ([f9fdec2](https://github.com/PMAPP-Org/SUNO_server/commit/f9fdec23e86c53b0cea96df80dcb261b5d4f90b5))


### Dependencias y build

* **deps:** bump python from `44cf179` to `632b142` in /server ([#252](https://github.com/PMAPP-Org/SUNO_server/issues/252)) ([74b5ac5](https://github.com/PMAPP-Org/SUNO_server/commit/74b5ac55e38b7046a42f3635c9f297c71d4039d8))
* **deps:** bump the actions group with 4 updates ([#253](https://github.com/PMAPP-Org/SUNO_server/issues/253)) ([4bb8c50](https://github.com/PMAPP-Org/SUNO_server/commit/4bb8c5002d8d0d992da77c00fea7e0b8d661ef10))
* **deps:** bump the python group in /server with 8 updates ([#254](https://github.com/PMAPP-Org/SUNO_server/issues/254)) ([d9cfcda](https://github.com/PMAPP-Org/SUNO_server/commit/d9cfcda2eb5ed6e39af5ffe0abe95a539a82152b))

## [0.30.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.29.2...v0.30.0) (2026-12-27)


### Agregado

* **inventario:** catálogos, solicitudes y movimientos de material por proyecto ([#246](https://github.com/PMAPP-Org/SUNO_server/issues/246)) ([80c5610](https://github.com/PMAPP-Org/SUNO_server/commit/80c56105fbd145eb4334bec13a759baefe7b180d))
* **mapa:** formularios como capas del mapa y cálculos en formularios ([#247](https://github.com/PMAPP-Org/SUNO_server/issues/247)) ([c20b80a](https://github.com/PMAPP-Org/SUNO_server/commit/c20b80af93c1990d9bf2ec6b8dfc311a6f774ff5))

## [0.29.2](https://github.com/PMAPP-Org/SUNO_server/compare/v0.29.1...v0.29.2) (2026-12-27)


### Documentación

* **seguridad:** protección de master y datos personales de correspondencia ([#240](https://github.com/PMAPP-Org/SUNO_server/issues/240)) ([8a9180f](https://github.com/PMAPP-Org/SUNO_server/commit/8a9180f59d2be04c6e9bc556db0315b395ad9344))

## [0.29.1](https://github.com/PMAPP-Org/SUNO_server/compare/v0.29.0...v0.29.1) (2026-12-27)


### Documentación

* **bugs:** versiones de las filas 63 y 66 del historial ([#248](https://github.com/PMAPP-Org/SUNO_server/issues/248)) ([8248152](https://github.com/PMAPP-Org/SUNO_server/commit/8248152109d037322a194f09db4a05c5d7ae0930))

## [0.29.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.28.0...v0.29.0) (2026-12-27)


### Agregado

* **infra:** redes de Compose segregadas, con la BD en una red interna ([#243](https://github.com/PMAPP-Org/SUNO_server/issues/243)) ([76802ac](https://github.com/PMAPP-Org/SUNO_server/commit/76802ac5146cb69f60967667709b79a03fa29903))


### Corregido

* **infra:** sustituye MinIO por SeaweedFS en desarrollo y prueba S3 de punta a punta ([#242](https://github.com/PMAPP-Org/SUNO_server/issues/242)) ([08ac201](https://github.com/PMAPP-Org/SUNO_server/commit/08ac201a07ea189c7963a15cec645430dca3ec9c))

## [0.28.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.27.0...v0.28.0) (2026-12-27)


### Agregado

* **correspondencia:** pieza C4b — cronograma de entregables ([#238](https://github.com/PMAPP-Org/SUNO_server/issues/238)) ([908743c](https://github.com/PMAPP-Org/SUNO_server/commit/908743cc151090f6c706eb4e14a5b4aa4f278976))

## [0.27.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.26.2...v0.27.0) (2026-12-26)


### Agregado

* **accesos:** asignar usuarios y roles por proyecto ([#222](https://github.com/PMAPP-Org/SUNO_server/issues/222)) ([7ddba83](https://github.com/PMAPP-Org/SUNO_server/commit/7ddba830d8c4757e44e2f7913acf02242ddd717a))
* **correspondencia:** pieza C4a — responsables y seguimiento dentro de SUNO ([#234](https://github.com/PMAPP-Org/SUNO_server/issues/234)) ([f6c7991](https://github.com/PMAPP-Org/SUNO_server/commit/f6c7991eee4fcc96e6dcda708222112f54d0da8f))
* **proyectos:** enviar a la app los proyectos visibles ([#223](https://github.com/PMAPP-Org/SUNO_server/issues/223)) ([7505da7](https://github.com/PMAPP-Org/SUNO_server/commit/7505da7a7359a9b09249bff0b267edd44a07561d))


### Corregido

* **seguridad:** sqlparse 0.6.1 y excepciones de Pillow y wcmatch ([#226](https://github.com/PMAPP-Org/SUNO_server/issues/226)) ([4f42268](https://github.com/PMAPP-Org/SUNO_server/commit/4f42268f6595906c2dc3ed287743debcc2333dc5))


### Dependencias y build

* **deps:** bump grafana/grafana from 13.3.2 to 13.4.0 in /infra ([#219](https://github.com/PMAPP-Org/SUNO_server/issues/219)) ([6ae74ef](https://github.com/PMAPP-Org/SUNO_server/commit/6ae74ef9b99af4b78cdaa563aba9bea3400d98b7))
* **deps:** bump prom/prometheus from v3.16.0 to v3.17.0 in /infra ([#218](https://github.com/PMAPP-Org/SUNO_server/issues/218)) ([78c5236](https://github.com/PMAPP-Org/SUNO_server/commit/78c5236f336d0fd62f2487cadc36320ffe806e84))
* **deps:** bump the actions group with 4 updates ([#220](https://github.com/PMAPP-Org/SUNO_server/issues/220)) ([3c91378](https://github.com/PMAPP-Org/SUNO_server/commit/3c9137864c7ce07deff85232217c616306e8dcd8))
* **deps:** bump the python group in /server with 8 updates ([#221](https://github.com/PMAPP-Org/SUNO_server/issues/221)) ([d5538cf](https://github.com/PMAPP-Org/SUNO_server/commit/d5538cffc6d810d49bd9f3711637319df962e62e))

## [0.26.2](https://github.com/PMAPP-Org/SUNO_server/compare/v0.26.1...v0.26.2) (2026-12-19)


### Corregido

* **correspondencia:** el correo que repite un Message-ID va a «Por clasificar» ([#215](https://github.com/PMAPP-Org/SUNO_server/issues/215)) ([50b225d](https://github.com/PMAPP-Org/SUNO_server/commit/50b225d12f2495c32d561399d0c4a60923bdba03))

## [0.26.1](https://github.com/PMAPP-Org/SUNO_server/compare/v0.26.0...v0.26.1) (2026-12-19)


### Corregido

* **correspondencia:** límite en «Probar conexión» y Message-ID largos ([#212](https://github.com/PMAPP-Org/SUNO_server/issues/212)) ([c0c9415](https://github.com/PMAPP-Org/SUNO_server/commit/c0c941569b7a1c7f75547d9f091d27a4b0cf1a24))

## [0.26.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.25.1...v0.26.0) (2026-12-19)


### Agregado

* **correspondencia:** pieza C3 — Microsoft 365 y Outlook por Graph ([#210](https://github.com/PMAPP-Org/SUNO_server/issues/210)) ([d9e7b55](https://github.com/PMAPP-Org/SUNO_server/commit/d9e7b55887fcd635f4ceba33c3b2b528a1952d73))

## [0.25.1](https://github.com/PMAPP-Org/SUNO_server/compare/v0.25.0...v0.25.1) (2026-12-18)


### Corregido

* **docker:** parchea login y passwd en la imagen (CVE-2026-150246) ([#194](https://github.com/PMAPP-Org/SUNO_server/issues/194)) ([cc117cb](https://github.com/PMAPP-Org/SUNO_server/commit/cc117cbe019cf6cac0d25f2fa6798f422e7bc13b))


### Dependencias y build

* **deps:** bump prom/blackbox-exporter from v0.29.1 to v0.30.0 in /infra ([#190](https://github.com/PMAPP-Org/SUNO_server/issues/190)) ([05e9e6b](https://github.com/PMAPP-Org/SUNO_server/commit/05e9e6beeb80e2037d9df9cb5493659165798e2d))
* **deps:** bump the python group in /server with 8 updates ([#191](https://github.com/PMAPP-Org/SUNO_server/issues/191)) ([bbe01b9](https://github.com/PMAPP-Org/SUNO_server/commit/bbe01b90d3d65ed2a4447a8bbfc4717f15fd9fb7))

## [0.25.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.24.0...v0.25.0) (2026-12-13)


### Agregado

* **correspondencia:** pieza C2 — ingesta automática de correo por IMAP ([#186](https://github.com/PMAPP-Org/SUNO_server/issues/186)) ([6b2e921](https://github.com/PMAPP-Org/SUNO_server/commit/6b2e9219260742060639d3ba4ff6edd2d6752239))


### Corregido

* **ci:** huella de gitleaks del falso positivo de C2 con el commit del squash ([#189](https://github.com/PMAPP-Org/SUNO_server/issues/189)) ([d82cf94](https://github.com/PMAPP-Org/SUNO_server/commit/d82cf94685274889a8cb535cfc9fe3db1f77422a))

## [0.24.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.23.0...v0.24.0) (2026-12-12)


### Agregado

* **correspondencia:** pieza C1 — registro de comunicaciones y directorio ([#166](https://github.com/PMAPP-Org/SUNO_server/issues/166)) ([87e90a3](https://github.com/PMAPP-Org/SUNO_server/commit/87e90a31e3a4249c8584641d26b5c89686227f18))


### Corregido

* **deps:** Django 5.2.20 (avisos de seguridad, uno crítico) ([#172](https://github.com/PMAPP-Org/SUNO_server/issues/172)) ([5d4cf47](https://github.com/PMAPP-Org/SUNO_server/commit/5d4cf47d9bae633249f4272e91ff4e00a1ab5cee))
* **docker:** parchea util-linux en la imagen (CVE-2026-53613, CVE-2026-53615) ([#168](https://github.com/PMAPP-Org/SUNO_server/issues/168)) ([025eae4](https://github.com/PMAPP-Org/SUNO_server/commit/025eae4cabbbd0865e95e8e6662d5c253118a39a))
* **flujo:** la página del flujo de caja baja de ~1,4 s a ~0,5 s ([#173](https://github.com/PMAPP-Org/SUNO_server/issues/173)) ([fcd77a2](https://github.com/PMAPP-Org/SUNO_server/commit/fcd77a25c9367f07fd88762cd3d97c46b33d786f))

## [0.23.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.22.0...v0.23.0) (2026-12-09)


### Agregado

* **costos:** pieza 7b — flujo de caja proyectado por obra ([#159](https://github.com/PMAPP-Org/SUNO_server/issues/159)) ([d117f88](https://github.com/PMAPP-Org/SUNO_server/commit/d117f88474d4811711a2adb4b35e94208862e64a))


### Corregido

* **ci:** filelock sin vulnerabilidades y prueba de combustible independiente de la fecha ([#156](https://github.com/PMAPP-Org/SUNO_server/issues/156)) ([6d1f2f9](https://github.com/PMAPP-Org/SUNO_server/commit/6d1f2f9937c510bf88f044ce4e3c5c6de7eb0149))


### Dependencias y build

* **deps:** bump grafana/grafana from 13.3.1 to 13.3.2 in /infra ([#141](https://github.com/PMAPP-Org/SUNO_server/issues/141)) ([03421a8](https://github.com/PMAPP-Org/SUNO_server/commit/03421a8954d5a197eddbe3c6e2aa24ec6b0280df))
* **deps:** bump postgres from `ca0bd48` to `ce81150` in /infra/backup ([#139](https://github.com/PMAPP-Org/SUNO_server/issues/139)) ([f10be6d](https://github.com/PMAPP-Org/SUNO_server/commit/f10be6d1bb4f31924ecb6d03cf4c453a074d1d70))
* **deps:** bump postgres from 16 to 16 in /infra ([#143](https://github.com/PMAPP-Org/SUNO_server/issues/143)) ([9c86c5d](https://github.com/PMAPP-Org/SUNO_server/commit/9c86c5d58cb86459698f923083f2de5f401fbd9d))
* **deps:** bump prom/alertmanager from v0.35.0 to v0.35.1 in /infra ([#142](https://github.com/PMAPP-Org/SUNO_server/issues/142)) ([881f3e5](https://github.com/PMAPP-Org/SUNO_server/commit/881f3e52ef2d8234433e5195c6c23ed0f8912bb3))
* **deps:** bump python from `935c3c5` to `44cf179` in /server ([#140](https://github.com/PMAPP-Org/SUNO_server/issues/140)) ([7e59c46](https://github.com/PMAPP-Org/SUNO_server/commit/7e59c46fe9f60bfdf0db7101aa4ca6815e473520))
* **deps:** bump the actions group with 4 updates ([#144](https://github.com/PMAPP-Org/SUNO_server/issues/144)) ([a5beb6d](https://github.com/PMAPP-Org/SUNO_server/commit/a5beb6de01d390adb54ab8bfab2cdd70a464135c))
* **deps:** bump the python group in /server with 6 updates ([#145](https://github.com/PMAPP-Org/SUNO_server/issues/145)) ([644a1ce](https://github.com/PMAPP-Org/SUNO_server/commit/644a1ce35c19a4f1988f54f80cec6684904b721d))

## [0.22.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.21.3...v0.22.0) (2026-12-05)


### Agregado

* **costos:** pieza 7a — cierre mensual por obra y EAC por método ([#137](https://github.com/PMAPP-Org/SUNO_server/issues/137)) ([dd1bb9b](https://github.com/PMAPP-Org/SUNO_server/commit/dd1bb9becf46f558a40cb7bb7638eaf0e8232dae))

## [0.21.3](https://github.com/PMAPP-Org/SUNO_server/compare/v0.21.2...v0.21.3) (2026-12-04)


### Corregido

* **docker:** aplicar el parche de zlib en la imagen ([#128](https://github.com/PMAPP-Org/SUNO_server/issues/128)) ([7db6788](https://github.com/PMAPP-Org/SUNO_server/commit/7db678814b07fbd22ba064e9121ed86e1b4a0c83))


### Dependencias y build

* **deps:** bump prom/node-exporter from v1.12.1 to v1.13.1 in /infra ([#123](https://github.com/PMAPP-Org/SUNO_server/issues/123)) ([8ca5915](https://github.com/PMAPP-Org/SUNO_server/commit/8ca5915ded3ce53158f98d1403d1fb4d3efd567b))
* **deps:** bump prometheuscommunity/postgres-exporter from v0.20.1 to v0.21.1 in /infra ([#124](https://github.com/PMAPP-Org/SUNO_server/issues/124)) ([75e572c](https://github.com/PMAPP-Org/SUNO_server/commit/75e572c14b40523826be5c3ee6323ca5c52877a7))
* **deps:** bump the actions group with 6 updates ([#125](https://github.com/PMAPP-Org/SUNO_server/issues/125)) ([f4b8d80](https://github.com/PMAPP-Org/SUNO_server/commit/f4b8d809c643d35343e508822f3f7796ff607327))
* **deps:** bump the python group in /server with 7 updates ([#126](https://github.com/PMAPP-Org/SUNO_server/issues/126)) ([12a5b03](https://github.com/PMAPP-Org/SUNO_server/commit/12a5b03412b2fb9d4df7e26ef4a160273fa9f991))

## [0.21.2](https://github.com/PMAPP-Org/SUNO_server/compare/v0.21.1...v0.21.2) (2026-11-29)


### Corregido

* **infra:** Caddy suelta las conexiones ociosas hacia la API antes que uvicorn ([#121](https://github.com/PMAPP-Org/SUNO_server/issues/121)) ([6d939d0](https://github.com/PMAPP-Org/SUNO_server/commit/6d939d0895c7bbcc701288028d5dd8e8ae228698))

## [0.21.1](https://github.com/PMAPP-Org/SUNO_server/compare/v0.21.0...v0.21.1) (2026-11-29)


### Corregido

* **docker:** aplicar los parches de libpam y libzstd en la imagen ([#116](https://github.com/PMAPP-Org/SUNO_server/issues/116)) ([c16bc8a](https://github.com/PMAPP-Org/SUNO_server/commit/c16bc8aada093f9ad3b67fe25f5026a1c8c30c95))
* tanda de deuda ([#86](https://github.com/PMAPP-Org/SUNO_server/issues/86), [#88](https://github.com/PMAPP-Org/SUNO_server/issues/88), [#89](https://github.com/PMAPP-Org/SUNO_server/issues/89), [#92](https://github.com/PMAPP-Org/SUNO_server/issues/92), [#103](https://github.com/PMAPP-Org/SUNO_server/issues/103), [#106](https://github.com/PMAPP-Org/SUNO_server/issues/106), [#107](https://github.com/PMAPP-Org/SUNO_server/issues/107)) ([#114](https://github.com/PMAPP-Org/SUNO_server/issues/114)) ([9ca26a6](https://github.com/PMAPP-Org/SUNO_server/commit/9ca26a675b2fb0d817a4b092e811db03a1d6b769))


### Rendimiento

* **sync:** altas en bloque en el push, prueba de carga abierta y métrica de latencia ([#119](https://github.com/PMAPP-Org/SUNO_server/issues/119)) ([70ccd30](https://github.com/PMAPP-Org/SUNO_server/commit/70ccd300db03cd522f6e52bb883bb0cba91ba096))


### Documentación

* **bugs:** KI-01 resuelto tras la primera corrida verde de la prueba de carga ([#120](https://github.com/PMAPP-Org/SUNO_server/issues/120)) ([5906e8f](https://github.com/PMAPP-Org/SUNO_server/commit/5906e8fb99be1d9f667ad64e13db0c230528f35a))

## [0.21.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.20.0...v0.21.0) (2026-11-24)


### Agregado

* **labor:** tareo nominal, costo de mano de obra y conciliación de nómina ([#108](https://github.com/PMAPP-Org/SUNO_server/issues/108)) ([987ace3](https://github.com/PMAPP-Org/SUNO_server/commit/987ace303ce447845b54e58fad5fa2cd11777345))


### Corregido

* **labor:** la prueba de carga del tareo usa 2 s en CI, como Control ([#111](https://github.com/PMAPP-Org/SUNO_server/issues/111)) ([1a0e8d2](https://github.com/PMAPP-Org/SUNO_server/commit/1a0e8d2b2f91a80208c03dc73cea0cc461540926))


### Documentación

* architecture (C4), ADRs, bug history and known problems ([#93](https://github.com/PMAPP-Org/SUNO_server/issues/93)) ([9adcbb2](https://github.com/PMAPP-Org/SUNO_server/commit/9adcbb24c3dadc6e8dcc1577057347fb35b6d767))


### Dependencias y build

* **deps:** bump caddy from 2-alpine to 2-alpine in /infra ([#99](https://github.com/PMAPP-Org/SUNO_server/issues/99)) ([fcd6730](https://github.com/PMAPP-Org/SUNO_server/commit/fcd67303f999f7d835b7940e02fcc3ed175b7384))
* **deps:** bump grafana/grafana from 13.3.0 to 13.3.1 in /infra ([#98](https://github.com/PMAPP-Org/SUNO_server/issues/98)) ([eed65b2](https://github.com/PMAPP-Org/SUNO_server/commit/eed65b2f456c6cfefe31d52914901ad8e108c1aa))
* **deps:** bump prom/alertmanager from v0.34.2 to v0.35.0 in /infra ([#97](https://github.com/PMAPP-Org/SUNO_server/issues/97)) ([c5de39f](https://github.com/PMAPP-Org/SUNO_server/commit/c5de39f30c4c486b2cc57489473c7d40e8657e37))
* **deps:** bump prom/prometheus from v3.15.1 to v3.16.0 in /infra ([#81](https://github.com/PMAPP-Org/SUNO_server/issues/81)) ([43a7bba](https://github.com/PMAPP-Org/SUNO_server/commit/43a7bba87b7c0493d58fcc73a3e85882fdd6d36b))
* **deps:** bump the actions group across 1 directory with 4 updates ([#82](https://github.com/PMAPP-Org/SUNO_server/issues/82)) ([ef6928a](https://github.com/PMAPP-Org/SUNO_server/commit/ef6928a0234caf192dcc2a84d58997aaf75cbccd))
* **deps:** bump the python group in /server with 6 updates ([#100](https://github.com/PMAPP-Org/SUNO_server/issues/100)) ([8b47bc0](https://github.com/PMAPP-Org/SUNO_server/commit/8b47bc0dfe6a99042597c7c65e4c4ac9d56da652))

## [0.20.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.19.0...v0.20.0) (2026-11-18)


### Agregado

* **materials:** material catalog, warehouses, purchases and consumption cuts posted to the cost ledger ([#84](https://github.com/PMAPP-Org/SUNO_server/issues/84)) ([2ffec42](https://github.com/PMAPP-Org/SUNO_server/commit/2ffec42fd849b90c0c28ad838503b9897725f1af))

## [0.19.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.18.0...v0.19.0) (2026-11-15)


### Agregado

* **contracts:** subcontracts and piecework with certificates posted to the cost ledger ([#79](https://github.com/PMAPP-Org/SUNO_server/issues/79)) ([3bbd619](https://github.com/PMAPP-Org/SUNO_server/commit/3bbd619d0a218fdd3e86a8d63d816e418481418f))

## [0.18.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.17.3...v0.18.0) (2026-11-14)


### Agregado

* **costs:** cost ledger and cost control (CPI, EAC, TCPI) ([#75](https://github.com/PMAPP-Org/SUNO_server/issues/75)) ([54af3c0](https://github.com/PMAPP-Org/SUNO_server/commit/54af3c05bbb6a17506e47fe811d9c026f02882b3))

## [0.17.3](https://github.com/PMAPP-Org/SUNO_server/compare/v0.17.2...v0.17.3) (2026-11-13)


### Corregido

* **control:** pulido de la página de control a 390 px, nombres largos y pruebas sin fecha ([#73](https://github.com/PMAPP-Org/SUNO_server/issues/73)) ([600d746](https://github.com/PMAPP-Org/SUNO_server/commit/600d74686ee830cc1f58bcc15e07cc4daf9d74bb))

## [0.17.2](https://github.com/PMAPP-Org/SUNO_server/compare/v0.17.1...v0.17.2) (2026-11-12)


### Dependencias y build

* **deps:** bump grafana/grafana from 13.2.4 to 13.3.0 in /infra ([#63](https://github.com/PMAPP-Org/SUNO_server/issues/63)) ([f842779](https://github.com/PMAPP-Org/SUNO_server/commit/f8427794e8ab93c101ea223adee0ac811eb74b08))
* **deps:** bump prom/alertmanager from v0.34.1 to v0.34.2 in /infra ([#62](https://github.com/PMAPP-Org/SUNO_server/issues/62)) ([4ddf9ad](https://github.com/PMAPP-Org/SUNO_server/commit/4ddf9ad67654424ab513823acf87343776ffd4f2))

## [0.17.1](https://github.com/PMAPP-Org/SUNO_server/compare/v0.17.0...v0.17.1) (2026-11-12)


### Corregido

* **control:** show fixed range-error texts instead of the exception message ([#70](https://github.com/PMAPP-Org/SUNO_server/issues/70)) ([854e3ce](https://github.com/PMAPP-Org/SUNO_server/commit/854e3ce380cd40838206d24cb8829fc300be52f0))

## [0.17.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.16.0...v0.17.0) (2026-11-12)


### Agregado

* **control:** earned value control page for projects ([#67](https://github.com/PMAPP-Org/SUNO_server/issues/67)) ([19e2253](https://github.com/PMAPP-Org/SUNO_server/commit/19e2253102bebdce7721e7cd2e5ed2bb3dcc06f9))

## [0.16.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.15.0...v0.16.0) (2026-11-11)


### Agregado

* **sync:** per-row capture data and item catalog for field quantities ([#65](https://github.com/PMAPP-Org/SUNO_server/issues/65)) ([7117e7e](https://github.com/PMAPP-Org/SUNO_server/commit/7117e7e1eb0c85b8b7c6a858190a42cb891d7597))

## [0.15.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.14.0...v0.15.0) (2026-11-10)


### ⚠ BREAKING CHANGES

* rename visits to records across the server ([#60](https://github.com/PMAPP-Org/SUNO_server/issues/60))

### Agregado

* **equipment:** M&E module: datasheet, preoperational, maintenance, fuel, transport, usage reports ([5bdadcc](https://github.com/PMAPP-Org/SUNO_server/commit/5bdadcc177645e76f4d5e500a8badbea4ca991ff))
* **equipment:** web registration of field records for operators ([68bd4d1](https://github.com/PMAPP-Org/SUNO_server/commit/68bd4d1852f081c1e5ac74e39dc6f09a441a519e))


### Corregido

* **api:** reject non-string timestamps ([897d466](https://github.com/PMAPP-Org/SUNO_server/commit/897d4669a267fe38f9aeddc74495954871d25e48))
* **ci:** restore deployment and quality gates ([e13f822](https://github.com/PMAPP-Org/SUNO_server/commit/e13f8224391795e0a9267b8e3a25c9fd2d2a6f98))
* **deploy:** continuously publish master to production ([e2e507e](https://github.com/PMAPP-Org/SUNO_server/commit/e2e507ef6b3cd298117e0837b42b2ac87a0efab0))
* **deploy:** persist admin IP allowlist ([a720426](https://github.com/PMAPP-Org/SUNO_server/commit/a72042632798b862af915f2478988ff2dab8620b))


### Dependencias y build

* **deps:** bump the python group across 1 directory with 9 updates ([#59](https://github.com/PMAPP-Org/SUNO_server/issues/59)) ([ddbf47f](https://github.com/PMAPP-Org/SUNO_server/commit/ddbf47fc59cb9e719f82e295775e1144acd695ea))


### Refactorización

* rename visits to records across the server ([#60](https://github.com/PMAPP-Org/SUNO_server/issues/60)) ([390d7ed](https://github.com/PMAPP-Org/SUNO_server/commit/390d7eda38833b10f1b89d1ca3c22f8a1e50b74e))

## [0.14.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.13.0...v0.14.0) (2026-11-08)


### ⚠ BREAKING CHANGES

* rename the visitacampo package and infrastructure to suno ([#57](https://github.com/PMAPP-Org/SUNO_server/issues/57))

### Agregado

* add section access and equipment management ([103fb31](https://github.com/PMAPP-Org/SUNO_server/commit/103fb31c1418d3a3416f03265b247bfb4a0f0010))
* **brand:** integrate cartographic visual system ([afe4d0f](https://github.com/PMAPP-Org/SUNO_server/commit/afe4d0f14c405f8c483347d4079bbca044a18fa8))
* **equipment:** add catalog collections ([26484ed](https://github.com/PMAPP-Org/SUNO_server/commit/26484ed10b9e3c527cd341b5da3848128f4f6716))
* **equipment:** peek panels, QR payload, hourly costing and cost dashboard ([5bcbbf2](https://github.com/PMAPP-Org/SUNO_server/commit/5bcbbf2f2dc5e1533b8075f66d7016f0c9ccce4d))
* **equipment:** QR identification with printable labels and manual lookup (EQ-05) ([3822611](https://github.com/PMAPP-Org/SUNO_server/commit/38226117d420c640c334d31a80b32610cdaaa5ae))


### Corregido

* **equipment:** scope collection type links through scoped_qs ([a1fcc11](https://github.com/PMAPP-Org/SUNO_server/commit/a1fcc11022e88b98715c3e637555b8ec05db8388))


### Dependencias y build

* **deps:** bump prom/blackbox-exporter from v0.29.0 to v0.29.1 in /infra ([#51](https://github.com/PMAPP-Org/SUNO_server/issues/51)) ([c5ac960](https://github.com/PMAPP-Org/SUNO_server/commit/c5ac9604fda7177850dbcedbbd5a8a28fa045d2f))
* **deps:** bump prom/prometheus from v3.15.0 to v3.15.1 in /infra ([#50](https://github.com/PMAPP-Org/SUNO_server/issues/50)) ([d9ea585](https://github.com/PMAPP-Org/SUNO_server/commit/d9ea5855d2724de80ee1b9e44756c6f2473dd1ce))
* **deps:** bump the actions group with 4 updates ([#52](https://github.com/PMAPP-Org/SUNO_server/issues/52)) ([96a858a](https://github.com/PMAPP-Org/SUNO_server/commit/96a858accd4b6045a6a86e2157a933c64068e1e1))


### Refactorización

* rename the visitacampo package and infrastructure to suno ([#57](https://github.com/PMAPP-Org/SUNO_server/issues/57)) ([5406bb1](https://github.com/PMAPP-Org/SUNO_server/commit/5406bb11b5f9ab9812bd8a201f36e8fda2b676c9))

## [0.13.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.12.0...v0.13.0) (2026-11-06)


### Agregado

* **matrix:** matriz de homologación y ubicación (servidor) ([#56](https://github.com/PMAPP-Org/SUNO_server/issues/56)) ([cbb74eb](https://github.com/PMAPP-Org/SUNO_server/commit/cbb74eb5eabbab575898cfc3cf79d6330dcaa009))


### Documentación

* **plan:** registro de cierre del módulo de presupuestos ([#54](https://github.com/PMAPP-Org/SUNO_server/issues/54)) ([9bd29fc](https://github.com/PMAPP-Org/SUNO_server/commit/9bd29fcb2c70f3414d0cb8126f07012cf21b382c))

## [0.12.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.11.0...v0.12.0) (2026-11-03)


### Agregado

* **budgets:** presupuestos del proyecto con versión contractual y vigente ([#53](https://github.com/PMAPP-Org/SUNO_server/issues/53)) ([2466469](https://github.com/PMAPP-Org/SUNO_server/commit/24664694166327aef849312cd5f8302a83683252))


### Documentación

* **plan:** registro de cierre de la etapa 1 del módulo de costos ([#48](https://github.com/PMAPP-Org/SUNO_server/issues/48)) ([b816fd7](https://github.com/PMAPP-Org/SUNO_server/commit/b816fd759ddf37decfcea9921e4901e174424e96))

## [0.11.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.10.0...v0.11.0) (2026-11-01)


### Agregado

* **projects:** avance de campo vinculado al cronograma (servidor) ([#46](https://github.com/PMAPP-Org/SUNO_server/issues/46)) ([694aa99](https://github.com/PMAPP-Org/SUNO_server/commit/694aa995c17ab5f01d3c466ddd61e67f0dc725f2))

## [0.10.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.9.0...v0.10.0) (2026-10-31)


### Agregado

* **infra:** E2E Fase 0 infrastructure (Caddy default_sni, ENV_FILE) and procedure ([#43](https://github.com/PMAPP-Org/SUNO_server/issues/43)) ([39c11f7](https://github.com/PMAPP-Org/SUNO_server/commit/39c11f7492a523d407668d9afa16287621fe5fb6))
* **projects:** módulo de costos, etapa 1 — cronograma desde MS Project (servidor) ([#45](https://github.com/PMAPP-Org/SUNO_server/issues/45)) ([427f073](https://github.com/PMAPP-Org/SUNO_server/commit/427f0739719318022c5d720233e19926982f1bcc))

## [0.9.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.8.0...v0.9.0) (2026-10-29)


### Agregado

* C5 formularios y C6 exportaciones geográficas y PDF ([#37](https://github.com/PMAPP-Org/SUNO_server/issues/37)) ([ae782ad](https://github.com/PMAPP-Org/SUNO_server/commit/ae782ad63b85acfbc4f5ded426101b1063bd7ce8))


### Documentación

* **plan:** progress through Fases A-C; open C4-C6 PRs and review findings ([#39](https://github.com/PMAPP-Org/SUNO_server/issues/39)) ([dfac167](https://github.com/PMAPP-Org/SUNO_server/commit/dfac1672bb911f33cd0356c0cc1b4a9eef0d668b))


### Dependencias y build

* **deps:** fix new CVEs in lockfiles and the base image ([#40](https://github.com/PMAPP-Org/SUNO_server/issues/40)) ([c69030a](https://github.com/PMAPP-Org/SUNO_server/commit/c69030aceb9517d54eb4171850214145fe5fa241))

## [0.8.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.7.0...v0.8.0) (2026-10-18)


### Agregado

* **forms:** line and polygon field types (Fase C) ([#33](https://github.com/PMAPP-Org/SUNO_server/issues/33)) ([24bd623](https://github.com/PMAPP-Org/SUNO_server/commit/24bd623da998cb0344c60f09af826f8b3f9e6db6))
* **layers:** reference GeoJSON layers per organization (Fase C) ([#35](https://github.com/PMAPP-Org/SUNO_server/issues/35)) ([9214fe3](https://github.com/PMAPP-Org/SUNO_server/commit/9214fe367a5827728397598b31c813c4d67349a2))
* **web:** redesign SUNO public and workspace ([#36](https://github.com/PMAPP-Org/SUNO_server/issues/36)) ([dc1e430](https://github.com/PMAPP-Org/SUNO_server/commit/dc1e430e41e2f7f56424672b71ee6c40e1cf6c40))

## [0.7.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.6.0...v0.7.0) (2026-10-18)


### Agregado

* **sync:** only the author or a supervisor can edit or delete a visit ([#31](https://github.com/PMAPP-Org/SUNO_server/issues/31)) ([b500081](https://github.com/PMAPP-Org/SUNO_server/commit/b500081cd5fc26c2401cedead4231b3521e640bd))

## [0.6.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.5.0...v0.6.0) (2026-10-18)


### Agregado

* **basemaps:** offline basemap packages per organization (Fase B) ([#27](https://github.com/PMAPP-Org/SUNO_server/issues/27)) ([5792ce7](https://github.com/PMAPP-Org/SUNO_server/commit/5792ce7fb41b2acde927c2c55e65e54f89ab53f3))


### Corregido

* **web:** separate public platform access from admin ([#28](https://github.com/PMAPP-Org/SUNO_server/issues/28)) ([88764b9](https://github.com/PMAPP-Org/SUNO_server/commit/88764b92c997ba97fc19ed76a704289f04708cd4))

## [0.5.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.4.0...v0.5.0) (2026-10-18)


### Agregado

* **authn:** rotate the JWT signing key with two live keys (ADR-008) ([#20](https://github.com/PMAPP-Org/SUNO_server/issues/20)) ([816df5b](https://github.com/PMAPP-Org/SUNO_server/commit/816df5b022ad32b3544a404ed203777bb0a23812))
* **privacy:** record the data subject's authorization (Ley 1581, art. 9) ([#25](https://github.com/PMAPP-Org/SUNO_server/issues/25)) ([40ff3c4](https://github.com/PMAPP-Org/SUNO_server/commit/40ff3c4960948e2162e3b8efeb50f7d8868faf84))
* **ui:** add SUNO website and branded administration ([#24](https://github.com/PMAPP-Org/SUNO_server/issues/24)) ([fbc6cab](https://github.com/PMAPP-Org/SUNO_server/commit/fbc6cab7f9fe64f6506b65117529a17e942837a5))


### Corregido

* **api:** contract conformance, two server defects, blocking DAST conformance and IDOR check ([#23](https://github.com/PMAPP-Org/SUNO_server/issues/23)) ([3a71dba](https://github.com/PMAPP-Org/SUNO_server/commit/3a71dba8fd637a6a73532fd36252e1d194a07db6))
* **ci:** deploy secrets for the reusable workflow; regenerate runtime lock ([#18](https://github.com/PMAPP-Org/SUNO_server/issues/18)) ([44b9278](https://github.com/PMAPP-Org/SUNO_server/commit/44b9278d9a9dc57740532c9f7723e4b3607619c8))


### Documentación

* **plan:** Ley 1581 mechanics done; notice text pending legal review ([#26](https://github.com/PMAPP-Org/SUNO_server/issues/26)) ([a1acb18](https://github.com/PMAPP-Org/SUNO_server/commit/a1acb185da8164a4f61bf8955179c7ca9f322d7c))

## [0.4.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.3.0...v0.4.0) (2026-10-18)


### Agregado

* **security:** findings map, isolation and query-budget tests, load test (Paso 25) ([#17](https://github.com/PMAPP-Org/SUNO_server/issues/17)) ([9202f95](https://github.com/PMAPP-Org/SUNO_server/commit/9202f9511b8e8ffa8249b90dd39920582cf568f3))


### Documentación

* **plan:** Paso 16 and 24 status; OWASP A04 with TrustStore ([#16](https://github.com/PMAPP-Org/SUNO_server/issues/16)) ([ceb937d](https://github.com/PMAPP-Org/SUNO_server/commit/ceb937d832559edde41fbb98cd998f9a7524337e))


### Dependencias y build

* **deps:** bump the python group in /server with 2 updates ([#15](https://github.com/PMAPP-Org/SUNO_server/issues/15)) ([f0f402a](https://github.com/PMAPP-Org/SUNO_server/commit/f0f402abf4c88e8a79eab14d2a8ceba7c020f6e3))
* **deps:** safe Python bumps with regenerated locks; defer major migrations ([#13](https://github.com/PMAPP-Org/SUNO_server/issues/13)) ([7a58781](https://github.com/PMAPP-Org/SUNO_server/commit/7a587811225bc6a71b6aee2c36ce7e489b8cafc1))

## [0.3.0](https://github.com/PMAPP-Org/SUNO_server/compare/v0.2.0...v0.3.0) (2026-10-17)


### ⚠ BREAKING CHANGES

* split the server out of the monorepo into SUNO_server

### Agregado

* **admin:** allow disabling admin OTP during development (EXC-003) ([#11](https://github.com/PMAPP-Org/SUNO_server/issues/11)) ([1a36235](https://github.com/PMAPP-Org/SUNO_server/commit/1a36235e6d10a4c35017df3c9442ef1ba1113ce9))
* **backoffice:** org-scoped Django Admin with review, export and data rights (Paso 24) ([#12](https://github.com/PMAPP-Org/SUNO_server/issues/12)) ([1141f9d](https://github.com/PMAPP-Org/SUNO_server/commit/1141f9d0473bc2eef0f9f41ce19a89309a326b77))
* offline visit capture with photos and signature (Paso 22) ([#21](https://github.com/PMAPP-Org/SUNO_server/issues/21)) ([8085204](https://github.com/PMAPP-Org/SUNO_server/commit/80852049d2fbe3ad1491ffc91a14dac635766ab8))


### Documentación

* **plan:** Paso 18 status (client upload queue, background on device pending) ([#9](https://github.com/PMAPP-Org/SUNO_server/issues/9)) ([fe2d91c](https://github.com/PMAPP-Org/SUNO_server/commit/fe2d91cf570a4d02db54e17978d978d14cc75d31))
* **plan:** remaining work verified against the code; Paso 23 status ([#10](https://github.com/PMAPP-Org/SUNO_server/issues/10)) ([ec16fb0](https://github.com/PMAPP-Org/SUNO_server/commit/ec16fb066a9a6d545b832272c8c7ce3b2c10ca4c))
* **sgsi:** point to the transferred issues ([#3](https://github.com/PMAPP-Org/SUNO_server/issues/3) → [#6](https://github.com/PMAPP-Org/SUNO_server/issues/6), [#5](https://github.com/PMAPP-Org/SUNO_server/issues/5) → [#7](https://github.com/PMAPP-Org/SUNO_server/issues/7)) ([#8](https://github.com/PMAPP-Org/SUNO_server/issues/8)) ([256b18b](https://github.com/PMAPP-Org/SUNO_server/commit/256b18b2eb647714bbf42f0fd5185479e8a631cd))


### Dependencias y build

* split the server out of the monorepo into SUNO_server ([190dc2f](https://github.com/PMAPP-Org/SUNO_server/commit/190dc2faddb467983ebace636fa58e6549e12ac3))

## [0.2.0](https://github.com/PMAPP-Org/Seguimiento_Proyectos/compare/v0.1.0...v0.2.0) (2026-10-17)


### Agregado

* **app:** design system, Spanish l10n and a gate against hardcoded UI ([649eedb](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/649eedb680315d5733e4db4696c42f476e01ecad))
* **app:** dynamic form renderer with server parity (Paso 21) ([123fe00](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/123fe00ee0bbeb2ff45ff49f91ca8cea40b8b640))
* **app:** dynamic form renderer with server parity (Paso 21) ([b337ac2](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/b337ac25610e899a135300152f4fb9ad6a28619f))
* **app:** sistema de diseño, textos en ARB y gate contra UI hardcodeada ([e0d6839](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/e0d6839516cde6a2e07a5522b7ca6ea97f0c4d83))
* **ci:** add Semgrep OWASP SAST, PR template, CODEOWNERS and CHANGELOG baseline ([657968d](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/657968de1695f364bd81c48a3fd2ef2556634988))
* **ci:** Semgrep OWASP, plantilla de PR, CODEOWNERS y CHANGELOG ([81085a2](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/81085a2e83ca13a0763f56b5793ffaad7e4a9fb9))
* endurecimiento de prod, backups cifrados con simulacro, retención y monitoreo del servidor ([0084c34](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/0084c343c54503c819ba3cce9d5b3bd1c35d88fd))
* **infra:** encrypted, rotated backups with a restore drill in CI ([cd9382c](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/cd9382c981b5e4fb6637ca1b59508c105b1fce45))
* **infra:** hardened VPS provisioning and automated deploy with rollback ([3405f27](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/3405f27e55b0a321ba83875b9bb92809cb0db004))
* **infra:** hardened VPS provisioning and automated deploy with rollback ([bf2a15e](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/bf2a15efdfac487eeb427e62af10b22e39ec495d))
* **infra:** server health monitoring with tested alerts and external uptime checks ([2b9da59](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/2b9da59f87f10ea684ac2480f70e839b6fc9a848))
* merge app design system ([#8](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/8)) ([e0d6839](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/e0d6839516cde6a2e07a5522b7ca6ea97f0c4d83))
* merge auth audit and Android release ([#2](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/2)) ([47212de](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/47212deb1753937d8afba44ec1ca7a2a4a48e3e7))
* merge auth hardening and admin MFA ([#11](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/11)) ([219512b](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/219512b6c0e800b4dfdc7cf6b2530c83b7a8f43f))
* merge dynamic form renderer ([#13](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/13)) ([123fe00](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/123fe00ee0bbeb2ff45ff49f91ca8cea40b8b640))
* merge production hardening and backups ([#6](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/6)) ([0084c34](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/0084c343c54503c819ba3cce9d5b3bd1c35d88fd))
* merge provisioning and deployment ([#12](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/12)) ([3405f27](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/3405f27e55b0a321ba83875b9bb92809cb0db004))
* merge repository governance and Semgrep ([#7](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/7)) ([81085a2](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/81085a2e83ca13a0763f56b5793ffaad7e4a9fb9))
* **server:** enforce security-log retention and run the worker in compose ([d1ea48e](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/d1ea48ec53e7f325498649a76115362083191be5))
* **server:** mandatory MFA for Django Admin (TOTP + backup codes) ([4f85655](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/4f85655671f98237af51b7f9934422ac5c1b42de))
* **server:** Paso 15 (reuso de tokens, rate limiting) y MFA obligatorio en el Admin ([219512b](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/219512b6c0e800b4dfdc7cf6b2530c83b7a8f43f))
* **server:** refresh-token reuse detection, grace window and API rate limiting (Paso 15) ([661702b](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/661702b9d5b1c591c801a9c17e4689a7aed8a106))
* **server:** write an audit trail for authentication events ([14b3070](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/14b3070a187fb68cdf213d253a86ed80fedc220b))


### Corregido

* **app:** make the Android release build publishable and keep data on-device ([c0c1a41](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/c0c1a419607a295a62ad17aa977ea82079fc7849))
* **ci:** clear Semgrep OWASP findings and pin Semgrep with a hashed lock ([2256edd](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/2256edda6df1353daa10c4d45ebba49f82648502))
* **ci:** remove a stray ')' in the DAST login step and lint workflows with actionlint ([e757d82](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/e757d82acce6e2bd22e71e5f067b550bb2979bfa))
* **ci:** repair the worker check and compare restored data without pg_dump's restrict key ([2e58428](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/2e5842817c0c04fc7979bbd6d50f0679b662513d))
* **infra:** make the api healthcheck speak to gunicorn the way Caddy does ([b5cce2c](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/b5cce2c4421ca7868dfd5199e92ab48df6cf724a))
* **infra:** record the running image in infra/.env ([4b9994d](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/4b9994d5db34f132bb647bf946700706c4bad1e4))
* **infra:** run compose from infra/ so COMPOSE_FILE paths resolve; lint fixes ([710896d](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/710896d5a98d18c9acc748c5cbf27171c066e9d3))
* **infra:** stop sending HSTS twice and harden API response headers ([addface](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/addface0c6f488c026a728a32e8cd6f62357f5d8))
* **server:** harden production settings and lock /admin to allowed origins ([2d62da6](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/2d62da6359c9e81d6fecc934ad411c02bc0367df))
* **server:** make ruff, mypy and check --deploy pass on master ([d4d9fe2](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/d4d9fe2e9031b79c0c71dbe919615b7edb57241f))
* **server:** redact the credential after an Authorization scheme in logs ([c1dbb0e](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/c1dbb0e386d65e7f1c8c17386ca9b2bcce6e1588))


### Documentación

* document lockfile workflow and security gates in CONTRIBUTING ([df276dd](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/df276dd616572d351507ff4aef4ec195c8c513ab))
* map OWASP Top 10:2025 and ISO 27001 controls to automated gates ([82fb007](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/82fb007b2e492818220191c3bf035a19612fa9ca))
* merge ISMS package ([#9](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/9)) ([6016be3](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/6016be33c91192706207e0292f3cc4784a622bc0))
* merge operations runbooks ([#10](https://github.com/PMAPP-Org/Seguimiento_Proyectos/issues/10)) ([1ded006](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/1ded006198cb3a28c3ae719896170f694f7cb7ce))
* **ops:** runbooks de operación, SECURITY.md y seguimiento al día ([1ded006](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/1ded006198cb3a28c3ae719896170f694f7cb7ce))
* **ops:** runbooks, SECURITY.md and progress tracking brought up to date ([8105b28](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/8105b2802cda1bb5eafbecacb99a4004c7582ed5))
* **security:** draft ISMS pack - SoA, risk register, policies, assets and personal data ([7ae282c](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/7ae282c1c39e567b45536e5b6d408881b5fdb3c5))
* **security:** paquete del SGSI — SoA, riesgos, políticas, activos y datos personales ([6016be3](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/6016be33c91192706207e0292f3cc4784a622bc0))


### Dependencias y build

* force LF for shell scripts, Dockerfile, Caddyfile and lockfiles ([f568f0c](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/f568f0cd8125c4416a87184034e43530dd07d031))
* run the API as a numeric non-root user over read-only code ([92a048a](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/92a048aaa1cbbde6f38e383a4aa9461e8468a020))
* **server:** hash-locked dependencies and digest-pinned base image ([355e7bc](https://github.com/PMAPP-Org/Seguimiento_Proyectos/commit/355e7bc5d854bfe1eb7cd64c781d04f4e77823ce))

## [0.1.0] (2026-08-07)

Línea base de versionado: el estado del repositorio en el commit `dd2d536`, anterior a la línea base de seguridad ISO/IEC 27001 y OWASP Top 10:2025. No tiene tag publicado. La primera release automática enumerará, a partir de aquí, todos los cambios posteriores.

### Agregado

- Backend Django 5 + Django Ninja: autenticación con JWT EdDSA, refresh tokens hasheados (`selector.verifier`) con rotación y rate limiting de login (django-axes); sync push/pull con cursor incremental y tombstones; adjuntos direccionados por contenido con presign/commit verificado; formularios declarativos con meta-schema versionado; cola de trabajos con lease, heartbeat y reaper (Paso 19, sin revisión previa).
- App Flutter: almacén local cifrado (Drift + SQLCipher) con un único escritor, motor de sync (outbox, CAS, cursor), autenticación cliente con TLS estricto, login, captura con GPS y una foto, y sincronización manual.
- Infraestructura: Docker Compose con Caddy y PostgreSQL, imagen del backend, contrato OpenAPI 3.1 y CI inicial.

Para el detalle previo a esta versión, ver `git log`; no se reconstruye retroactivamente como changelog.
