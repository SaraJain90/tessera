from uuid import UUID

from tessera.acl.principals import ANYONE, UserIdentity, principals_for, verified_domain

USER = UUID("00000000-0000-0000-0000-0000000000aa")
GROUP = UUID("00000000-0000-0000-0000-0000000000bb")
TENANT = UUID("00000000-0000-0000-0000-000000000001")


def test_principals_include_user_groups_verified_domain_and_anyone() -> None:
    identity = UserIdentity(USER, TENANT, "rahul@college.edu", (GROUP,), "College.edu")
    assert principals_for(identity) == sorted(
        [ANYONE, f"user:{USER}", f"group:{GROUP}", "domain:college.edu"]
    )


def test_email_domain_alone_gives_no_domain_principal() -> None:
    identity = UserIdentity(USER, TENANT, "rahul@college.edu")
    assert principals_for(identity) == sorted([ANYONE, f"user:{USER}"])


def test_sign_in_domain_counts_only_when_tenant_verified_it() -> None:
    assert verified_domain("College.EDU", ["college.edu"]) == "college.edu"
    assert verified_domain("gmail.com", ["college.edu"]) is None
    assert verified_domain(None, ["college.edu"]) is None
