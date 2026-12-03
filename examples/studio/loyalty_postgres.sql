-- Loyalty programme schema (PostgreSQL). Import it in the editor with "Import schema file".
CREATE SCHEMA IF NOT EXISTS loyalty;

CREATE TABLE loyalty.members (
    member_id      BIGSERIAL PRIMARY KEY,
    card_no        VARCHAR(19)  NOT NULL UNIQUE,
    email          VARCHAR(320),
    mobile_no      VARCHAR(20),
    tier_cd        VARCHAR(10)  NOT NULL DEFAULT 'BLUE' CHECK (tier_cd IN ('BLUE', 'SILVER', 'GOLD', 'PLATINUM')),
    enrolled_on    DATE         NOT NULL,
    home_store_id  INTEGER
);
COMMENT ON TABLE  loyalty.members IS 'One row per enrolled loyalty member';
COMMENT ON COLUMN loyalty.members.card_no IS 'Printed card number (PAN-style, not a payment card)';

CREATE TABLE loyalty.stores (
    store_id   INTEGER PRIMARY KEY,
    store_nm   VARCHAR(120) NOT NULL,
    city       VARCHAR(80),
    opened_on  DATE
);

CREATE TABLE loyalty.point_txns (
    txn_id      BIGINT       NOT NULL,
    member_id   BIGINT       NOT NULL REFERENCES loyalty.members (member_id) ON DELETE CASCADE,
    store_id    INTEGER,
    txn_ts      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    points      INTEGER      NOT NULL,
    reason_cd   VARCHAR(12),
    CONSTRAINT pk_point_txns PRIMARY KEY (txn_id)
);
ALTER TABLE loyalty.point_txns ADD CONSTRAINT fk_txn_store FOREIGN KEY (store_id) REFERENCES loyalty.stores (store_id);
ALTER TABLE loyalty.members ADD CONSTRAINT fk_member_home_store FOREIGN KEY (home_store_id) REFERENCES loyalty.stores (store_id);
CREATE INDEX ix_point_txns_member ON loyalty.point_txns (member_id, txn_ts);

CREATE VIEW loyalty.v_member_balance AS
SELECT m.member_id, m.card_no, SUM(t.points) AS points_balance
FROM loyalty.members m JOIN loyalty.point_txns t ON t.member_id = m.member_id
GROUP BY m.member_id, m.card_no;

GRANT SELECT ON ALL TABLES IN SCHEMA loyalty TO reporting;
