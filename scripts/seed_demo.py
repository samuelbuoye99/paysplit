"""Create the demo account used by scripts/demo.py.

Idempotent: safe to run repeatedly. Uses the mock providers, so it needs no
third-party keys.

    python scripts/seed_demo.py

Prints DEMO_EMAIL / DEMO_PASSWORD (both defined below).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings
from app.core.security import hash_password
from app.database import SessionLocal
from app.models.beneficiary import Beneficiary
from app.models.kyc import KYC
from app.models.savings import Savings
from app.models.split_rule import SplitRule
from app.models.user import User
from app.models.virtual_account import VirtualAccount

DEMO_EMAIL = "demo@paysplit.example.com"
DEMO_PASSWORD = "Str0ngPassw0rd!"
NAIRA = 100


def main() -> None:
    if not settings.using_mocks:
        print("This seed is for the sandbox simulator. Providers are real.")
        print("Set PAYMENTS_PROVIDER/DVA_PROVIDER/KYC_PROVIDER=mock to use it.")
        return

    with SessionLocal() as db:
        user = db.query(User).filter(User.email == DEMO_EMAIL).one_or_none()

        if user is None:
            user = User(
                first_name="Ada",
                last_name="Obi",
                email=DEMO_EMAIL,
                password_hash=hash_password(DEMO_PASSWORD),
                phone_number="08030000000",
            )
            db.add(user)
            db.flush()
            print("created user")
        else:
            print("user already exists")

        kyc = db.query(KYC).filter(KYC.user_id == user.id).one_or_none()

        if kyc is None:
            kyc = KYC(user_id=user.id)
            db.add(kyc)

        kyc.nin_status = kyc.bvn_status = "verified"
        kyc.liveness_status = kyc.face_match_status = "verified"
        kyc.overall_status = "verified"
        kyc.provider = "mock"

        account = (
            db.query(VirtualAccount)
            .filter(VirtualAccount.user_id == user.id)
            .one_or_none()
        )

        if account is None:
            account = VirtualAccount(
                user_id=user.id,
                provider="mock",
                account_number="9012345678",
                account_name="PAYSPLIT - ADA OBI",
                bank_name="Mock Commercial Bank",
                account_status="active",
                identification_status="verified",
                is_active=True,
            )
            db.add(account)

        people = [
            ("Friend (10%)", "1111111111", "999"),
            ("Mum", "2222222222", "999"),
            ("Brother", "3333333333", "999"),
        ]

        for name, number, bank in people:
            exists = (
                db.query(Beneficiary)
                .filter(
                    Beneficiary.user_id == user.id,
                    Beneficiary.account_number == number,
                )
                .one_or_none()
            )

            if exists is None:
                db.add(
                    Beneficiary(
                        user_id=user.id,
                        account_name=name.upper(),
                        account_number=number,
                        bank_name="Mock Commercial Bank",
                        bank_code=bank,
                        recipient_code=f"RCP_mock_{bank}_{number}",
                        is_verified=True,
                        is_active=True,
                    )
                )

        db.flush()

        goal = (
            db.query(Savings)
            .filter(Savings.user_id == user.id, Savings.name == "Rent")
            .one_or_none()
        )

        if goal is None:
            goal = Savings(
                user_id=user.id,
                name="Rent",
                target_amount=5_000_000 * NAIRA,
            )
            db.add(goal)
            db.flush()

        if db.query(SplitRule).filter(SplitRule.user_id == user.id).count() == 0:
            friend = (
                db.query(Beneficiary)
                .filter(Beneficiary.account_number == "1111111111",
                        Beneficiary.user_id == user.id)
                .one()
            )
            mum = (
                db.query(Beneficiary)
                .filter(Beneficiary.account_number == "2222222222",
                        Beneficiary.user_id == user.id)
                .one()
            )
            brother = (
                db.query(Beneficiary)
                .filter(Beneficiary.account_number == "3333333333",
                        Beneficiary.user_id == user.id)
                .one()
            )

            for rule in [
                SplitRule(user_id=user.id, beneficiary_id=friend.id,
                          name="Friend 10%", allocation_type="percentage",
                          amount=1000, priority=1),
                SplitRule(user_id=user.id, beneficiary_id=mum.id,
                          name="Mum", allocation_type="fixed",
                          amount=100_000 * NAIRA, priority=2),
                SplitRule(user_id=user.id, beneficiary_id=brother.id,
                          name="Brother", allocation_type="fixed",
                          amount=50_000 * NAIRA, priority=3),
                SplitRule(user_id=user.id, savings_id=goal.id,
                          name="Rent savings", allocation_type="fixed",
                          amount=200_000 * NAIRA, priority=4),
            ]:
                db.add(rule)

        db.commit()

    print()
    print("Demo account ready")
    print("  email     :", DEMO_EMAIL)
    print("  password  :", DEMO_PASSWORD)
    print("  account no:", "9012345678")
    print("  KYC       : verified (tier 2)")
    print("  rules     : 10% friend, 100k mum, 50k brother, 200k savings")


if __name__ == "__main__":
    main()
