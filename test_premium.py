import os, tempfile, time, hmac, hashlib, json
os.environ["WOLF_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test"
os.environ["WOLF_ADMIN_TOKEN"] = "adm"
os.environ["WOLF_NOTIFY_BOT_TOKEN"] = ""          # ไม่ยิง Discord ตอนเทสต์
os.environ["WOLF_PLINK_MONTHLY"] = "plink_m"
os.environ["WOLF_PLINK_YEARLY"] = "plink_y"
os.environ["WOLF_GRACE_HOURS"] = "24"
import wolf_store as st
st.init_db()
DAY = 86400
G1, G2, G3 = "111111111111111111", "222222222222222222", "333333333333333333"

# ---- store: ที่นั่งต่อเซิร์ฟเวอร์ ----
assert not st.get_premium("123456")["active"] and not st.guild_premium_active(G1)
exp = st.grant_seat("123456", G1, "m")
assert st.guild_premium_active(G1) and not st.guild_premium_active(G2)          # ที่นั่งผูกกับเซิร์ฟเวอร์เดียว
assert st.get_premium("123456")["active"]
exp2 = st.grant_seat("123456", G1, "m")                                          # เซิร์ฟเวอร์เดิม = ต่ออายุบนของเดิม
assert abs((exp2 - exp) - 31 * DAY) < 5
st.grant_seat("123456", G2, "m")                                                 # เซิร์ฟเวอร์ใหม่ = ที่นั่งใหม่ (ไม่ใช่ต่ออายุ)
assert st.guild_premium_active(G2) and len(st.get_premium("123456")["seats"]) == 2
st.revoke_seat(guild_id=G2); assert not st.guild_premium_active(G2) and st.guild_premium_active(G1)
st.revoke_seat(user_id="123456"); assert not st.get_premium("123456")["active"]

# หมดอายุ: ยังใช้ได้ในช่วง grace 24 ชม. แล้วปิด
st.grant_seat("123456", G3, "m", days=1 / 86400)
time.sleep(1.2)
assert st.guild_premium_active(G3) and not st.get_premium("123456")["active"]    # เว็บเห็นหมดแล้ว บอทยังมี grace
with st.connect() as db:
    db.execute("UPDATE premium_seats SET expires_at=? WHERE guild_id=?", (int(time.time()) - 25 * 3600, G3))
assert not st.guild_premium_active(G3)
st.revoke_seat(guild_id=G3)

# ---- Stripe webhook ----
from fastapi.testclient import TestClient
import api
c = TestClient(api.app)
SECRET = b"whsec_test"
_n = [0]
def sig(b, ts=None):
    ts = str(ts or int(time.time())); return f"t={ts},v1=" + hmac.new(SECRET, ts.encode() + b"." + b, hashlib.sha256).hexdigest()
def send(typ, obj, eid=None):
    _n[0] += 1
    body = json.dumps({"id": eid or f"evt_{_n[0]}", "type": typ, "data": {"object": obj}}).encode()
    return c.post("/stripe/webhook", content=body, headers={"Stripe-Signature": sig(body)})
def checkout(ref, cs="cs_1", **kw):
    return {"id": cs, "client_reference_id": ref, "payment_status": "paid", "currency": "usd", "payment_link": "plink_m", **kw}

body = b"{}"
assert c.post("/stripe/webhook", content=body, headers={"Stripe-Signature": "t=1,v1=bad"}).status_code == 400
assert c.post("/stripe/webhook", content=body, headers={"Stripe-Signature": sig(body, 1)}).status_code == 400   # เก่าเกิน

# (2) จ่าย 1 ครั้ง = 1 เซิร์ฟเวอร์: ใส่ 3 เซิร์ฟเวอร์ในลิงก์ ได้ตัวแรกตัวเดียว
assert send("checkout.session.completed", checkout(f"987654321_{G1}-{G2}-{G3}", "cs_a")).status_code == 200
assert st.guild_premium_active(G1) and not st.guild_premium_active(G2) and not st.guild_premium_active(G3)
seats = st.get_premium("987654321")["seats"]; assert len(seats) == 1 and seats[0]["plan"] == "m"

# Stripe ส่ง event เดิมซ้ำ ต้องไม่ต่ออายุซ้ำ
before = st.get_premium("987654321")["expires_at"]
assert send("checkout.session.completed", checkout(f"987654321_{G1}", "cs_a"), eid="evt_dup").status_code == 200
once = st.get_premium("987654321")["expires_at"]
r = send("checkout.session.completed", checkout(f"987654321_{G1}", "cs_a"), eid="evt_dup"); assert r.json().get("duplicate")
assert st.get_premium("987654321")["expires_at"] == once

# ซื้อเพิ่ม (เซิร์ฟเวอร์ใหม่) = ที่นั่งใหม่ ไม่ใช่ต่ออายุอันเดิม  แพ็กเกจรายปีดูจาก payment link
assert send("checkout.session.completed", checkout(f"987654321_{G2}", "cs_b", payment_link="plink_y", currency="thb")).status_code == 200
p = st.get_premium("987654321"); assert len(p["seats"]) == 2 and st.guild_premium_active(G2)
assert {s["guild_id"]: s["plan"] for s in p["seats"]} == {G1: "m", G2: "y"}

# ไม่มี/ผิดรูปแบบ client_reference_id หรือยังไม่จ่าย = ไม่ให้สิทธิ์
assert send("checkout.session.completed", checkout("987654321", "cs_c")).status_code == 200      # ไม่มีเซิร์ฟเวอร์
assert send("checkout.session.completed", checkout(f"abc_{G3}", "cs_d")).status_code == 200      # uid ไม่ใช่ตัวเลข
assert send("checkout.session.completed", {**checkout(f"987654321_{G3}", "cs_e"), "payment_status": "unpaid"}).status_code == 200
assert not st.guild_premium_active(G3)

# (3) รายเดือนตัดซ้ำ: checkout (subscription) แล้ว invoice.paid ต่ออายุ
G4, G5 = "444444444444444444", "555555555555555555"
assert send("checkout.session.completed", checkout(f"555000555_{G4}", "cs_s", mode="subscription", subscription="sub_1")).status_code == 200
first = st.guild_premium_info(G4)["expires_at"]
nxt = int(time.time()) + 61 * DAY
inv = {"id": "in_2", "subscription": "sub_1", "lines": {"data": [{"period": {"start": int(time.time()), "end": nxt}}]}}
assert send("invoice.paid", inv).status_code == 200
assert st.guild_premium_info(G4)["expires_at"] == nxt > first                                    # ต่ออายุ ไม่ใช่ซ้อนทับ
assert send("invoice.paid", {**inv, "subscription": None, "parent": {"subscription_details": {"subscription": "sub_1"}}}).status_code == 200  # API เวอร์ชันใหม่

# invoice.paid มาก่อน checkout (ลำดับไม่รับประกัน)
end5 = int(time.time()) + 29 * DAY
assert send("invoice.paid", {"id": "in_9", "subscription": "sub_2", "lines": {"data": [{"period": {"end": end5}}]}}).status_code == 200
assert send("checkout.session.completed", checkout(f"555000555_{G5}", "cs_t", mode="subscription", subscription="sub_2")).status_code == 200
assert st.guild_premium_info(G5)["active"]

# ยกเลิก subscription: ที่นั่งหมดอายุทันที (เหลือแค่ grace) ที่นั่งอื่นไม่โดน
assert send("customer.subscription.deleted", {"id": "sub_1"}).status_code == 200
assert st.guild_premium_info(G4)["expires_at"] <= int(time.time()) and st.guild_premium_info(G5)["active"]
assert send("customer.subscription.updated", {"id": "sub_2", "status": "active"}).status_code == 200
assert st.get_premium("555000555")["active"]
assert send("customer.subscription.updated", {"id": "sub_2", "status": "unpaid"}).status_code == 200
assert not st.get_premium("555000555")["active"]

# ---- /me/premium และ admin ----
assert c.get("/me/premium").status_code == 401
assert c.post("/admin/premium", json={"user_id": "987654321", "guild_id": G1, "revoke": True}).status_code == 403
H = {"X-Admin-Token": "adm"}
assert c.post("/admin/premium", json={"user_id": "987654321", "plan": "m"}, headers=H).status_code == 400   # ต้องระบุเซิร์ฟเวอร์
r = c.post("/admin/premium", json={"user_id": "987654321", "guild_id": G3, "plan": "m", "days": 7}, headers=H)
assert r.status_code == 200 and st.guild_premium_active(G3)
r = c.post("/admin/premium", json={"guild_id": G3, "revoke": True}, headers=H)
assert r.status_code == 200 and not st.guild_premium_active(G3) and st.guild_premium_active(G1)
print("ALL PREMIUM TESTS PASSED")
