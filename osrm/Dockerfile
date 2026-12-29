# Pre-baked Hong Kong OSRM container (MLD algorithm, car.lua profile).
# Build context must contain hong-kong-latest.osm.pbf (never committed to git).
ARG OSRM_IMAGE=ghcr.io/project-osrm/osrm-backend:v6.0.0

FROM ${OSRM_IMAGE} AS builder

WORKDIR /data
ARG OSM_PBF=hong-kong-latest.osm.pbf
COPY ${OSM_PBF} /data/hong-kong-latest.osm.pbf

RUN test -s /data/hong-kong-latest.osm.pbf \
    && osrm-extract -p /opt/car.lua /data/hong-kong-latest.osm.pbf \
    && osrm-partition /data/hong-kong-latest.osrm \
    && osrm-customize /data/hong-kong-latest.osrm \
    && rm -f /data/hong-kong-latest.osm.pbf

FROM ${OSRM_IMAGE} AS runtime

WORKDIR /data
COPY --from=builder /data/ /data/

ENV PORT=8080
EXPOSE 8080

CMD ["/bin/sh", "-c", "exec osrm-routed --algorithm mld --ip 0.0.0.0 --port ${PORT:-8080} --max-table-size 100 /data/hong-kong-latest.osrm"]
