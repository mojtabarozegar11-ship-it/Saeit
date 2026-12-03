from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.conf import settings
from django.urls import reverse

from core.education_quality import audit_course, publication_ready
from core.models import (
    EducationAssessment, EducationQuestion, EducationCourse, EducationEnrollment, EducationLesson,
    EducationPresentation, EducationProgress, EducationResource, EducationTrack,
    EducationCertificate, EducationBookmark, Order, OrderItem, Product,
    LedgerEntry,
)
from mojprop_education.models import EducationPrivateAsset, EducationPrivateAssetAccess
from mpw_commerce.models import (
    CommerceInvoice, CommerceReceipt, CommerceFulfillment, CommerceOrderRequest,
)
from services.mojtaba_tron_owner_receiver import approved_recipient
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
from unittest.mock import patch


class EducationPlatformTests(TestCase):
    def setUp(self):
        self.track = EducationTrack.objects.create(
            key="test-track", title="مسیر آزمایشی", description="آموزش آزمایشی", level="test"
        )
        self.course = EducationCourse.objects.create(
            track=self.track,
            title="دوره آزمایشی",
            slug="test-course",
            summary="شرح کامل دوره",
            syllabus=["مقدمه", "مبانی", "تمرین", "پروژه"],
            prerequisites="مبانی اولیه",
            outcome="توانایی اجرای پروژه",
            is_free=True,
            active=True,
            approved=True,
            quality_status="published",
        )

    def test_quality_gate_blocks_incomplete_course(self):
        result = audit_course(self.course)
        self.assertFalse(result.ready)
        self.assertFalse(publication_ready(self.course))
        self.assertIn("lessons", [k for k, ok in result.checks.items() if not ok])

    def test_quality_gate_accepts_complete_course(self):
        EducationLesson.objects.create(course=self.course, title="درس اول", active=True)
        EducationResource.objects.create(course=self.course, kind="جزوه", title="منبع اول", active=True, approved=True)
        EducationPresentation.objects.create(
            course=self.course, title="اسلاید تدریس", audience="teacher",
            slide_count=20, active=True, approved=True, quality_status="published",
        )
        self.assertTrue(audit_course(self.course).ready)
        self.assertTrue(publication_ready(self.course))

    def test_presentation_supports_teacher_professor_and_coach(self):
        for audience in ("teacher", "professor", "coach"):
            presentation = EducationPresentation.objects.create(
                course=self.course, title=f"اسلاید {audience}", audience=audience
            )
            self.assertEqual(presentation.audience, audience)

    def test_education_course_detail_is_public_only_when_approved(self):
        response = self.client.get("/education/course/test-course/")
        self.assertEqual(response.status_code, 200)
        self.course.approved = False
        self.course.save(update_fields=["approved"])
        response = self.client.get("/education/course/test-course/")
        self.assertEqual(response.status_code, 404)

    def test_authenticated_learner_can_open_approved_course_detail(self):
        user = get_user_model().objects.create_user(username="course-reader", password="pass")
        self.client.force_login(user)
        response = self.client.get("/education/course/test-course/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.course.title)

    def test_anonymous_learner_can_open_free_preview_without_enrollment(self):
        lesson = EducationLesson.objects.create(
            course=self.course, title="پیش‌نمایش عمومی", active=True, is_free_preview=True
        )
        response = self.client.get(f"/education/course/test-course/lesson/{lesson.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, lesson.title)

    def test_education_audit_command_is_read_only(self):
        before = self.course.updated_at
        call_command("education_audit")
        self.course.refresh_from_db()
        self.assertEqual(self.course.updated_at, before)

    def test_dashboard_requires_login(self):
        response = self.client.get("/education/dashboard/")
        self.assertEqual(response.status_code, 302)

    def test_free_enrollment_and_progress(self):
        user = get_user_model().objects.create_user(username="learner", password="pass")
        self.client.force_login(user)
        response = self.client.post("/education/course/test-course/enroll/")
        self.assertEqual(response.status_code, 200)
        enrollment = EducationEnrollment.objects.get(course=self.course, user=user)
        lesson = EducationLesson.objects.create(course=self.course, title="درس", active=True, is_free_preview=True)
        response = self.client.post(f"/education/course/test-course/lesson/{lesson.pk}/complete/")
        self.assertEqual(response.status_code, 200)
        progress = EducationProgress.objects.get(enrollment=enrollment, lesson=lesson)
        self.assertTrue(progress.completed)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, "completed")

    def _make_private_asset(self, storage_key="course/lesson.pdf", payload=b"paid course file"):
        self.course.is_free = False
        self.course.save(update_fields=["is_free"])
        resource = EducationResource.objects.create(
            course=self.course, kind="جزوه", title="فایل پولی", is_free=False,
            active=True, approved=True,
        )
        return EducationPrivateAsset.objects.create(
            resource=resource, site_key="mojprop", storage_key=storage_key,
            file_name="lesson.pdf", content_type="application/pdf",
            file_size=len(payload), sha256=hashlib.sha256(payload).hexdigest(),
            active=True, approved=True,
        )

    def test_private_education_download_requires_login(self):
        asset = self._make_private_asset()
        response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 302)

    def test_private_education_download_denies_unpaid_customer(self):
        user = get_user_model().objects.create_user(username="unpaid-file-reader", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset()
        with TemporaryDirectory() as root, TemporaryDirectory() as docroot, override_settings(
            MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=root, MPW_MOJPROP_DOCUMENT_ROOT=docroot
        ):
            response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_fails_closed_without_private_root(self):
        user = get_user_model().objects.create_user(username="missing-private-root", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset()
        with override_settings(MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=""):
            with patch("core.academy_views._has_paid_course_access", return_value=True):
                response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_rejects_storage_inside_public_app_root(self):
        user = get_user_model().objects.create_user(username="public-root-reader", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset()
        with TemporaryDirectory(dir=settings.BASE_DIR) as root, TemporaryDirectory() as docroot:
            with override_settings(
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=root, MPW_MOJPROP_DOCUMENT_ROOT=docroot
            ):
                with patch("core.academy_views._has_paid_course_access", return_value=True):
                    response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_rejects_private_root_inside_document_root(self):
        user = get_user_model().objects.create_user(username="public-html-reader", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset()
        with TemporaryDirectory() as docroot:
            private_root = Path(docroot) / "private-assets"
            private_root.mkdir()
            with override_settings(
                MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=str(private_root),
                MPW_MOJPROP_DOCUMENT_ROOT=docroot,
            ):
                with patch("core.academy_views._has_paid_course_access", return_value=True):
                    response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_rejects_wrong_tenant_asset(self):
        user = get_user_model().objects.create_user(username="wrong-tenant-reader", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset()
        asset.site_key = "mojplaywin"
        asset.save(update_fields=["site_key"])
        with patch("core.academy_views._has_paid_course_access", return_value=True):
            response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_rejects_path_traversal(self):
        user = get_user_model().objects.create_user(username="path-traversal-reader", password="pass")
        self.client.force_login(user)
        asset = self._make_private_asset(storage_key="../outside.pdf")
        with TemporaryDirectory() as root, TemporaryDirectory() as docroot, override_settings(
            MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=root, MPW_MOJPROP_DOCUMENT_ROOT=docroot
        ):
            with patch("core.academy_views._has_paid_course_access", return_value=True):
                response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_private_education_download_streams_verified_paid_file_and_audits(self):
        user = get_user_model().objects.create_user(username="paid-file-reader", password="pass")
        self.client.force_login(user)
        payload = b"verified paid MojProp education file"
        asset = self._make_private_asset(payload=payload)
        with TemporaryDirectory() as root, TemporaryDirectory() as docroot, override_settings(
            MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=root, MPW_MOJPROP_DOCUMENT_ROOT=docroot
        ):
            target = Path(root) / "course" / "lesson.pdf"
            target.parent.mkdir(parents=True)
            target.write_bytes(payload)
            with patch("core.academy_views._has_paid_course_access", return_value=True):
                response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), payload)
        self.assertEqual(response["Content-Length"], str(len(payload)))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(EducationPrivateAssetAccess.objects.filter(asset=asset, user=user).count(), 1)

    def test_private_education_download_rejects_file_hash_mismatch(self):
        user = get_user_model().objects.create_user(username="tampered-file-reader", password="pass")
        self.client.force_login(user)
        payload = b"original bytes"
        asset = self._make_private_asset(payload=payload)
        with TemporaryDirectory() as root, TemporaryDirectory() as docroot, override_settings(
            MPW_MOJPROP_PRIVATE_EDUCATION_ROOT=root, MPW_MOJPROP_DOCUMENT_ROOT=docroot
        ):
            target = Path(root) / "course" / "lesson.pdf"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"tampered bytes")
            with patch("core.academy_views._has_paid_course_access", return_value=True):
                response = self.client.get(reverse("education_private_asset_download", args=[asset.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(EducationPrivateAssetAccess.objects.count(), 0)

    def test_paid_course_requires_independently_verified_order_receipt(self):
        user = get_user_model().objects.create_user(username="buyer", password="pass")
        product = Product.objects.create(
            title="محصول دوره", product_type="education", price=Decimal("29.90"),
            currency="USD", active=True,
            metadata={"mpw_commerce": {
                "enabled": True, "site_key": "mojprop", "fulfillment": "digital",
            }},
        )
        self.course.is_free = False
        self.course.product = product
        self.course.save(update_fields=["is_free", "product"])
        self.client.force_login(user)
        response = self.client.post("/education/course/test-course/enroll/")
        self.assertEqual(response.status_code, 403)
        # A paid flag and matching product row are not proof of settlement.
        order = Order.objects.create(customer=user, status="paid", total=Decimal("29.90"), currency="USD")
        item = OrderItem.objects.create(order=order, product=product, quantity=1,
                                        unit_price=Decimal("29.90"), currency="USD")
        CommerceOrderRequest.objects.create(
            site_key="mojprop", idempotency_key=uuid4(), requested_product_id=product.pk,
            buyer=user, order=order, asset="TRX",
        )
        response = self.client.post("/education/course/test-course/enroll/")
        self.assertEqual(response.status_code, 403)

        issued = timezone.now()
        finalized = issued + timedelta(seconds=2)
        invoice = CommerceInvoice.objects.create(
            site_key="mojprop", order=order, asset="TRX", network="tron-mainnet",
            recipient=approved_recipient(), expected_sender="TBuyerWalletProofAddress",
            amount_atomic="119600000", total_usd=Decimal("29.90"),
            quote_usd_per_asset=Decimal("0.250000000000"), quote_source="coinbase",
            quote_observed_at=issued, sender_challenge_id="education-wallet-challenge",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=finalized + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        tx_hash = "e" * 64
        digest = "f" * 64
        receipt = CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash=tx_hash,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest=digest,
            backend="tron-mainnet-verified", finalized_at=finalized,
        )
        LedgerEntry.objects.create(
            order=order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference="mpw-commerce:" + receipt.network + ":" + tx_hash,
            metadata={"commerce_invoice_id": invoice.pk,
                      "evidence_digest": digest},
        )
        CommerceFulfillment.objects.create(
            item=item, kind=CommerceFulfillment.Kind.DIGITAL,
            status=CommerceFulfillment.Status.READY,
        )
        response = self.client.post("/education/course/test-course/enroll/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(EducationEnrollment.objects.filter(
            course=self.course, user=user, source="purchase").exists())

        # Every persisted tenant identity must agree before paid course access is granted.
        from core.academy_views import _has_paid_course_access
        cart = CommerceOrderRequest.objects.get(order=order)
        cart.site_key = "mojplaywin"
        cart.save(update_fields=["site_key"])
        self.assertFalse(_has_paid_course_access(self.course, user))
        cart.site_key = "mojprop"
        cart.save(update_fields=["site_key"])
        invoice.site_key = "mojplaywin"
        invoice.save(update_fields=["site_key"])
        self.assertFalse(_has_paid_course_access(self.course, user))
        invoice.site_key = "mojprop"
        invoice.save(update_fields=["site_key"])
        product.metadata["mpw_commerce"]["site_key"] = "mojplaywin"
        product.save(update_fields=["metadata"])
        self.assertFalse(_has_paid_course_access(self.course, user))

    def test_paid_course_access_is_revoked_by_refund_ledger_entry(self):
        user = get_user_model().objects.create_user(username="refund-buyer", password="pass")
        product = Product.objects.create(
            title="محصول دوره برگشتی", product_type="education", price=Decimal("29.90"),
            currency="USD", active=True,
            metadata={"mpw_commerce": {
                "enabled": True, "site_key": "mojprop", "fulfillment": "digital",
            }},
        )
        self.course.is_free = False
        self.course.product = product
        self.course.save(update_fields=["is_free", "product"])
        order = Order.objects.create(customer=user, status="paid", total=Decimal("29.90"), currency="USD")
        item = OrderItem.objects.create(order=order, product=product, quantity=1,
                                        unit_price=Decimal("29.90"), currency="USD")
        CommerceOrderRequest.objects.create(
            site_key="mojprop", idempotency_key=uuid4(), requested_product_id=product.pk,
            buyer=user, order=order, asset="TRX",
        )
        issued = timezone.now()
        finalized = issued + timedelta(seconds=2)
        invoice = CommerceInvoice.objects.create(
            site_key="mojprop", order=order, asset="TRX", network="tron-mainnet",
            recipient=approved_recipient(), expected_sender="TBuyerWalletProofAddress",
            amount_atomic="119600000", total_usd=Decimal("29.90"),
            quote_usd_per_asset=Decimal("0.250000000000"), quote_source="coinbase",
            quote_observed_at=issued, sender_challenge_id="education-wallet-challenge-refund",
            sender_signature_verified_at=issued, issued_at=issued,
            expires_at=finalized + timedelta(minutes=5),
            status=CommerceInvoice.Status.PAID,
        )
        tx_hash = "a" * 64
        digest = "b" * 64
        receipt = CommerceReceipt.objects.create(
            invoice=invoice, network=invoice.network, tx_hash=tx_hash,
            sender=invoice.expected_sender, recipient=invoice.recipient,
            amount_atomic=invoice.amount_atomic, evidence_digest=digest,
            backend="tron-mainnet-verified", finalized_at=finalized,
        )
        LedgerEntry.objects.create(
            order=order, payment_intent=None, entry_type="payment",
            amount=invoice.total_usd, currency="USD",
            reference="mpw-commerce:" + receipt.network + ":" + tx_hash,
            metadata={"commerce_invoice_id": invoice.pk,
                      "evidence_digest": digest},
        )
        CommerceFulfillment.objects.create(
            item=item, kind=CommerceFulfillment.Kind.DIGITAL,
            status=CommerceFulfillment.Status.READY,
        )
        self.client.force_login(user)
        self.assertEqual(self.client.post("/education/course/test-course/enroll/").status_code, 200)
        LedgerEntry.objects.create(
            order=order, payment_intent=None, entry_type="refund",
            amount=invoice.total_usd, currency="USD", reference="refund:test-education",
        )
        lesson = EducationLesson.objects.create(course=self.course, title="محتوای پولی", active=True)
        response = self.client.get(f"/education/course/test-course/lesson/{lesson.pk}/")
        self.assertEqual(response.status_code, 403)

    def test_certificate_is_publicly_verifiable(self):
        user = get_user_model().objects.create_user(username="graduate", password="pass")
        enrollment = EducationEnrollment.objects.create(course=self.course, user=user, status="completed")
        EducationCertificate.objects.create(enrollment=enrollment, code="EDU-VERIFY-001", title="گواهی آزمایشی")
        response = self.client.get("/education/certificate/EDU-VERIFY-001/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "EDU-VERIFY-001")

    def test_assessment_requires_enrollment(self):
        user = get_user_model().objects.create_user(username="examiner", password="pass")
        assessment = EducationAssessment.objects.create(
            course=self.course, title="آزمون", active=True, approved=True
        )
        self.client.force_login(user)
        response = self.client.get(
            f"/education/course/test-course/assessment/{assessment.pk}/"
        )
        self.assertEqual(response.status_code, 403)

    def test_bookmark_toggles(self):
        user = get_user_model().objects.create_user(username="reader", password="pass")
        lesson = EducationLesson.objects.create(
            course=self.course, title="درس نشانک", active=True
        )
        EducationEnrollment.objects.create(course=self.course, user=user, status="active")
        self.client.force_login(user)
        url = f"/education/course/test-course/lesson/{lesson.pk}/bookmark/"
        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["created"])
        self.assertTrue(EducationBookmark.objects.filter(user=user, lesson=lesson).exists())
        second = self.client.post(url)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["removed"])
        self.assertFalse(EducationBookmark.objects.filter(user=user, lesson=lesson).exists())
    def test_assessment_submission_renders_result_page(self):
        user = get_user_model().objects.create_user(username="result-user", password="pass")
        enrollment = EducationEnrollment.objects.create(course=self.course, user=user, status="active")
        assessment = EducationAssessment.objects.create(course=self.course, title="آزمون نتیجه", passing_score=50, active=True, approved=True)
        EducationQuestion.objects.create(assessment=assessment, prompt="دو بعلاوه دو؟", choices=["3", "4"], correct_index=1)
        self.client.force_login(user)
        response = self.client.post(f"/education/course/test-course/assessment/{assessment.pk}/submit/", {f"q_{assessment.questions.first().pk}": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نتیجه آزمون")
        self.assertContains(response, "100٪")

    def test_certificate_issue_redirects_to_dashboard(self):
        user = get_user_model().objects.create_user(username="cert-user", password="pass")
        EducationEnrollment.objects.create(course=self.course, user=user, status="completed")
        self.client.force_login(user)
        response = self.client.post("/education/course/test-course/certificate/issue/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/amozeshgah/dashboard/")
        self.assertEqual(EducationCertificate.objects.filter(enrollment__user=user).count(), 1)

    def test_education_catalog_filters_published_courses(self):
        second_track = EducationTrack.objects.create(key="second", title="مسیر دوم", description="دوم", level="test")
        EducationCourse.objects.create(track=second_track, title="دوره رایگان دوم", slug="second-free", summary="آموزش هوش مصنوعی", syllabus=["1", "2", "3", "4"], prerequisites="", outcome="مهارت", is_free=True, active=True, approved=True, quality_status="published")
        response = self.client.get("/education/?q=هوش+مصنوعی&access=free&track=second")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "دوره رایگان دوم")
        self.assertNotContains(response, "دوره آزمایشی")

    def test_quality_content_seed_keeps_courses_unpublished(self):
        school_track = EducationTrack.objects.create(key="school", title="مدرسه", description="مسیر مدرسه", level="test")
        self.course.track = school_track
        self.course.active = False
        self.course.approved = False
        self.course.quality_status = "draft"
        self.course.save(update_fields=["track", "active", "approved", "quality_status"])
        call_command("education_seed_quality_content")
        self.course.refresh_from_db()
        self.assertFalse(self.course.active)
        self.assertFalse(self.course.approved)
        self.assertEqual(self.course.quality_status, "draft")
        self.assertTrue(self.course.lessons.filter(active=True).exists())
        self.assertTrue(self.course.resources.filter(active=True, approved=True).exists())
        self.assertTrue(self.course.presentations.filter(active=True, approved=True).exists())

    def test_quality_content_seed_is_idempotent(self):
        call_command("education_seed_quality_content")
        first = (
            self.course.lessons.count(),
            self.course.resources.count(),
            self.course.presentations.count(),
        )
        call_command("education_seed_quality_content")
        second = (
            self.course.lessons.count(),
            self.course.resources.count(),
            self.course.presentations.count(),
        )
        self.assertEqual(first, second)


    def test_amozeshgah_is_canonical_and_legacy_education_urls_still_work(self):
        landing = self.client.get("/amozeshgah/")
        self.assertEqual(landing.status_code, 200)
        self.assertContains(landing, "مرکز آموزش")

        course = self.client.get("/amozeshgah/course/test-course/")
        self.assertEqual(course.status_code, 200)

        self.assertEqual(self.client.get("/education/").status_code, 200)
        self.assertEqual(self.client.get("/education/course/test-course/").status_code, 200)

        self.assertEqual(reverse("education"), "/amozeshgah/")
        self.assertEqual(
            reverse("education_course_detail", kwargs={"slug": "test-course"}),
            "/amozeshgah/course/test-course/",
        )
