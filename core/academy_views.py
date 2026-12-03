from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.conf import settings
from django.views.decorators.http import require_GET
from pathlib import Path, PurePosixPath
import hashlib
import os
import stat
import tempfile
from uuid import uuid4

from .models import (
    EducationTrack, EducationCourse, EducationResource, EducationLesson,
    EducationEnrollment, EducationProgress, EducationBookmark,
    EducationAssessment, EducationQuestion, EducationAttempt, EducationCertificate,
)
from mojprop_education.models import EducationPrivateAsset, EducationPrivateAssetAccess


def academy(request):
    # Data-first curriculum registry. Future Master Agent updates must follow
    # the project's owner-approval governance policy.
    tracks = [
        {"key": "school", "title": "مدرسه", "meta": "ابتدایی تا متوسطه", "text": "ریاضی، علوم، فارسی، زبان، مهارت‌های پایه و سواد دیجیتال با مسیر مرحله‌ای."},
        {"key": "konkur", "title": "کنکور", "meta": "متوسطه و کنکور", "text": "درس‌نامه، جزوه، تست، جمع‌بندی، آزمون و برنامه‌ریزی مطالعه برای مسیر کنکور."},
        {"key": "university", "title": "دانشگاه", "meta": "کارشناسی تا تحصیلات تکمیلی", "text": "دروس دانشگاهی، مهارت پژوهش، مقاله، داده، نرم‌افزار و آمادگی ورود به بازار کار."},
        {"key": "technical", "title": "فنی و حرفه‌ای", "meta": "مهارت و شغل", "text": "برنامه‌نویسی، هوش مصنوعی، طراحی، کسب‌وکار دیجیتال و مهارت‌های قابل درآمدزایی."},
        {"key": "agri", "title": "کشاورزی و تولید", "meta": "دانش تخصصی شرکت", "text": "کشت، باغداری، فرآوری، بسته‌بندی، کنترل کیفیت، زنجیره ارزش و بازار محصولات."},
        {"key": "industry", "title": "صنعت و زنجیره ارزش", "meta": "تولید تا بازار", "text": "توسعه محصول، تولید، عملیات، استاندارد، بسته‌بندی، فروش و مدیریت زنجیره."},
        {"key": "ai", "title": "هوش مصنوعی", "meta": "AI · Agents · Automation", "text": "مبانی هوش مصنوعی، عامل‌ها، اتوماسیون، طراحی سیستم و استفاده حرفه‌ای و مسئولانه."},
        {"key": "business", "title": "کسب‌وکار و درآمد", "meta": "Business · Commerce", "text": "بازاریابی، فروش، تجارت الکترونیک، برند، مالی و طراحی مدل درآمدی."},
    ]
    db_tracks = list(EducationTrack.objects.filter(active=True))
    if db_tracks:
        tracks = [{"key": x.key, "title": x.title, "meta": x.meta, "text": x.description} for x in db_tracks]
    course_q = request.GET.get("q", "").strip()
    track_key = request.GET.get("track", "").strip()
    access = request.GET.get("access", "").strip()
    course_qs = EducationCourse.objects.filter(active=True, approved=True).select_related("track")
    if course_q:
        from django.db.models import Q
        course_qs = course_qs.filter(Q(title__icontains=course_q) | Q(summary__icontains=course_q))
    if track_key:
        course_qs = course_qs.filter(track__key=track_key)
    if access == "free":
        course_qs = course_qs.filter(is_free=True)
    elif access == "paid":
        course_qs = course_qs.filter(is_free=False)
    courses = list(course_qs.order_by("track__sort_order", "title"))
    resources = [
        {"kind": "جزوه", "title": "کتابخانه جزوه‌های آموزشی", "text": "جزوه‌های سطح‌بندی‌شده، قابل مطالعه و قابل تکمیل برای هر مسیر.", "access": "رایگان محدود"},
        {"kind": "دوره", "title": "دوره‌های جامع مهارتی", "text": "درس‌نامه، ویدئو، تمرین، پروژه، آزمون و گواهی در مسیرهای منتخب.", "access": "رایگان + پولی"},
        {"kind": "آزمون", "title": "آزمون و ارزیابی", "text": "تمرین و سنجش مرحله‌ای برای شناسایی نقاط قوت و ضعف.", "access": "رایگان محدود"},
        {"kind": "پروژه", "title": "یادگیری پروژه‌محور", "text": "تبدیل آموخته‌ها به خروجی واقعی و نمونه‌کار قابل ارائه.", "access": "دوره‌های ویژه"},
    ]
    free_features = [
        "مطالعه بخشی از جزوه‌ها و درس‌نامه‌ها",
        "نمونه درس و تمرین محدود",
        "آزمون‌های منتخب و ارزیابی پایه",
        "مسیرهای پیشنهادی برای شروع یادگیری",
    ]
    paid_features = [
        "دوره کامل و فصل‌بندی‌شده",
        "جزوه و فایل‌های کامل آموزشی",
        "تمرین، پروژه و آزمون جامع",
        "گواهی، مسیر مهارتی و محتوای تخصصی",
    ]
    return render(request, "core/academy.html", {
        "tracks": tracks,
        "resources": resources,
        "courses": courses,
        "course_q": course_q, "track_key": track_key, "access": access,
        "free_features": free_features,
        "paid_features": paid_features,
    })


def education(request):
    """Canonical public entry point; /academy/ remains a compatibility URL."""
    return academy(request)


def _has_paid_course_access(course, user):
    """Paid learning access requires a verified MojProp-compatible receipt."""
    if course.is_free:
        return True
    if not getattr(user, "is_authenticated", False) or not course.product_id:
        return False
    from core.models import OrderItem
    from mpw_commerce.entitlements import has_verified_paid_order_item
    item_ids = OrderItem.objects.filter(
        order__customer=user, product_id=course.product_id,
        order__status="paid", order__currency="USD",
    ).values_list("pk", flat=True)
    return any(has_verified_paid_order_item(
        item_id, user.pk, allowed_kinds=("digital",), site_key="mojprop"
    ) for item_id in item_ids)


@login_required
def education_dashboard(request):
    enrollments = list(
        EducationEnrollment.objects.filter(user=request.user)
        .select_related("course", "course__track")
        .prefetch_related("progress", "course__lessons")
        .order_by("-updated_at")
    )
    cards = []
    for enrollment in enrollments:
        total = enrollment.course.lessons.filter(active=True).count()
        done = enrollment.progress.filter(completed=True).count()
        percent = round(done * 100 / total) if total else 0
        cards.append({"enrollment": enrollment, "total": total, "done": done, "percent": percent})
    certificates = EducationCertificate.objects.filter(enrollment__user=request.user).select_related("enrollment__course")
    attempts = EducationAttempt.objects.filter(user=request.user).select_related("assessment", "assessment__course").order_by("-submitted_at")[:20]
    certificate_course_ids = set(certificates.values_list("enrollment__course_id", flat=True))
    for card in cards:
        card["certificate_available"] = (
            card["enrollment"].status == "completed"
            and card["enrollment"].course_id not in certificate_course_ids
        )
    bookmarks = EducationBookmark.objects.filter(user=request.user).select_related("lesson", "lesson__course").order_by("-created_at")[:20]
    return render(request, "core/education_dashboard.html", {
        "cards": cards, "certificates": certificates, "attempts": attempts, "bookmarks": bookmarks,
    })


def education_course_detail(request, slug):
    course = get_object_or_404(
        EducationCourse.objects.select_related("track", "product").prefetch_related("lessons", "resources"),
        slug=slug,
        active=True,
        approved=True,
    )
    lessons = list(course.lessons.filter(active=True))
    resources = course.resources.filter(active=True, approved=True)
    assessments = course.assessments.filter(active=True, approved=True).prefetch_related("questions")
    enrollment = None
    progress_map = {}
    bookmarked = False
    if request.user.is_authenticated:
        enrollment = EducationEnrollment.objects.filter(course=course, user=request.user, status="active").first()
        if enrollment:
            progress_map = {p.lesson_id: p for p in enrollment.progress.all()}
    lesson_rows = [{"lesson": lesson, "progress": progress_map.get(lesson.id)} for lesson in lessons]
    return render(request, "core/education_course_detail.html", {
        "course": course,
        "lessons": lessons,
        "lesson_rows": lesson_rows,
        "resources": resources,
        "enrollment": enrollment,
        "progress_map": progress_map,
        "assessments": assessments,
    })


@login_required
def education_enroll(request, slug):
    if request.method != "POST":
        raise Http404
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    if not course.is_free:
        if not _has_paid_course_access(course, request.user):
            return JsonResponse({"ok": False, "error": "purchase_required"}, status=403)
        source = "purchase"
    else:
        source = "free"
    enrollment, created = EducationEnrollment.objects.get_or_create(
        course=course, user=request.user,
        defaults={"source": source},
    )
    return JsonResponse({"ok": True, "created": created, "enrollment_id": enrollment.pk})


def education_certificate(request, code):
    certificate = get_object_or_404(
        EducationCertificate.objects.select_related("enrollment__course"),
        code=code,
    )
    return render(request, "core/education_certificate.html", {"certificate": certificate})


@login_required
def education_issue_certificate(request, slug):
    if request.method != "POST":
        raise Http404
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    enrollment = get_object_or_404(EducationEnrollment, course=course, user=request.user, status="completed")
    if not _has_paid_course_access(course, request.user):
        return JsonResponse({"ok": False, "error": "purchase_required"}, status=403)
    certificate, created = EducationCertificate.objects.get_or_create(
        enrollment=enrollment,
        defaults={
            "code": f"EDU-{course.pk}-{request.user.pk}-{uuid4().hex[:12].upper()}",
            "title": f"گواهی پایان دوره {course.title}",
            "verification_note": "این گواهی فقط برای دوره تکمیل‌شده صادر می‌شود.",
        },
    )
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "created": created, "code": certificate.code})
    return redirect("education_dashboard")


@login_required
@require_GET
def education_private_asset_download(request, asset_id):
    """Stream a paid MojProp asset only after tenant-scoped settlement verification."""
    asset = get_object_or_404(
        EducationPrivateAsset.objects.select_related("resource__course__product"),
        pk=asset_id,
        site_key="mojprop",
        active=True,
        approved=True,
        resource__active=True,
        resource__approved=True,
        resource__is_free=False,
        resource__course__active=True,
        resource__course__approved=True,
        resource__course__is_free=False,
    )
    if not _has_paid_course_access(asset.resource.course, request.user):
        return JsonResponse({"ok": False, "error": "purchase_required"}, status=403)

    configured_root = str(getattr(settings, "MPW_MOJPROP_PRIVATE_EDUCATION_ROOT", "") or "").strip()
    configured_document_root = str(getattr(settings, "MPW_MOJPROP_DOCUMENT_ROOT", "") or "").strip()
    if not configured_root or not configured_document_root:
        return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)
    root = Path(configured_root)
    document_root = Path(configured_document_root)
    if not root.is_absolute() or not document_root.is_absolute():
        return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)
    try:
        root = root.resolve(strict=True)
        document_root = document_root.resolve(strict=True)
        base_root = Path(settings.BASE_DIR).resolve()
        if not root.is_dir() or not document_root.is_dir():
            return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)
        # The private store must be disjoint from BOTH the application root and
        # the explicitly configured cPanel domain document root. Reject either
        # nesting direction, not merely a private path beneath the app directory.
        for public_root in (base_root, document_root):
            try:
                root.relative_to(public_root)
                return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)
            except ValueError:
                pass
            try:
                public_root.relative_to(root)
                return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)
            except ValueError:
                pass
    except OSError:
        return JsonResponse({"ok": False, "error": "private_storage_unavailable"}, status=503)

    if asset.file_size <= 0 or asset.file_size > 100 * 1024 * 1024:
        raise Http404

    key = asset.storage_key
    relative = PurePosixPath(key)
    if (
        not key
        or "\\" in key
        or "\x00" in key
        or relative.is_absolute()
        or any(part in ("", ".", "..") for part in relative.parts)
    ):
        raise Http404
    source_stream = None
    snapshot = None
    try:
        target = root.joinpath(*relative.parts).resolve(strict=True)
        target.relative_to(root)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(str(target), flags)
        source_stream = os.fdopen(descriptor, "rb")
        file_stat = os.fstat(source_stream.fileno())
        if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_size != asset.file_size:
            raise Http404
        # Snapshot exactly the bytes whose digest is checked. The response never
        # streams from the mutable source inode after verification.
        snapshot = tempfile.SpooledTemporaryFile(
            max_size=8 * 1024 * 1024, mode="w+b", dir=str(root)
        )
        digest = hashlib.sha256()
        copied = 0
        for chunk in iter(lambda: source_stream.read(1024 * 1024), b""):
            copied += len(chunk)
            if copied > asset.file_size:
                raise Http404
            digest.update(chunk)
            snapshot.write(chunk)
        if copied != asset.file_size or not asset.sha256 or digest.hexdigest().lower() != asset.sha256.lower():
            raise Http404
        snapshot.seek(0)
    except (OSError, ValueError):
        if source_stream is not None:
            source_stream.close()
        if snapshot is not None:
            snapshot.close()
        raise Http404
    except Http404:
        if source_stream is not None:
            source_stream.close()
        if snapshot is not None:
            snapshot.close()
        raise
    finally:
        if source_stream is not None and not source_stream.closed:
            source_stream.close()

    EducationPrivateAssetAccess.objects.create(asset=asset, user=request.user)
    safe_filename = (asset.file_name or "download").replace("\\", "/").rsplit("/", 1)[-1] or "download"
    response = FileResponse(
        snapshot,
        as_attachment=True,
        filename=safe_filename,
        content_type=(asset.content_type if "\r" not in asset.content_type and "\n" not in asset.content_type else "application/octet-stream"),
    )
    response["Content-Length"] = str(file_stat.st_size)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["Vary"] = "Cookie"
    return response


def education_lesson(request, slug, lesson_id):
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    lesson = get_object_or_404(EducationLesson, pk=lesson_id, course=course, active=True)
    lessons = list(course.lessons.filter(active=True))
    position = next((i for i, item in enumerate(lessons) if item.id == lesson.id), 0)
    previous_lesson = lessons[position - 1] if position > 0 else None
    next_lesson = lessons[position + 1] if position + 1 < len(lessons) else None
    bookmarked = request.user.is_authenticated and EducationBookmark.objects.filter(user=request.user, lesson=lesson).exists()
    enrollment = None
    if request.user.is_authenticated:
        enrollment = EducationEnrollment.objects.filter(course=course, user=request.user, status="active").first()
    if enrollment and not _has_paid_course_access(course, request.user):
        enrollment = None
    if not enrollment:
        if not (course.is_free and lesson.is_free_preview):
            return JsonResponse({"ok": False, "error": "enrollment_required"}, status=403)
        return render(request, "core/education_lesson.html", {"course": course, "lesson": lesson, "enrollment": None, "progress": None, "previous_lesson": previous_lesson, "next_lesson": next_lesson, "lesson_position": position + 1, "lesson_total": len(lessons), "bookmarked": bookmarked})
    progress, _ = EducationProgress.objects.get_or_create(enrollment=enrollment, lesson=lesson)
    return render(request, "core/education_lesson.html", {"course": course, "lesson": lesson, "enrollment": enrollment, "progress": progress, "previous_lesson": previous_lesson, "next_lesson": next_lesson, "lesson_position": position + 1, "lesson_total": len(lessons), "bookmarked": bookmarked})


@login_required
def education_lesson_complete(request, slug, lesson_id):
    if request.method != "POST":
        raise Http404
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    lesson = get_object_or_404(EducationLesson, pk=lesson_id, course=course, active=True)
    enrollment = get_object_or_404(EducationEnrollment, course=course, user=request.user, status="active")
    if not _has_paid_course_access(course, request.user):
        return JsonResponse({"ok": False, "error": "purchase_required"}, status=403)
    progress, _ = EducationProgress.objects.get_or_create(enrollment=enrollment, lesson=lesson)
    progress.completed = True
    progress.progress_percent = 100
    progress.completed_at = timezone.now()
    progress.save()
    total = lesson.course.lessons.filter(active=True).count()
    done = enrollment.progress.filter(completed=True).count()
    if total and done >= total:
        enrollment.status = "completed"
        enrollment.completed_at = timezone.now()
        enrollment.save(update_fields=["status", "completed_at", "updated_at"])
    return JsonResponse({"ok": True, "completed_lessons": done, "total_lessons": total, "course_completed": enrollment.status == "completed"})


@login_required
def education_bookmark(request, slug, lesson_id):
    if request.method != "POST":
        raise Http404
    lesson = get_object_or_404(EducationLesson, pk=lesson_id, course__slug=slug, course__active=True, course__approved=True, active=True)
    bookmark = EducationBookmark.objects.filter(user=request.user, lesson=lesson).first()
    if bookmark:
        bookmark.delete()
        return JsonResponse({"ok": True, "created": False, "removed": True})
    bookmark = EducationBookmark.objects.create(user=request.user, lesson=lesson)
    return JsonResponse({"ok": True, "created": True, "removed": False, "bookmark_id": bookmark.pk})


@login_required
def education_assessment(request, slug, assessment_id):
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    assessment = get_object_or_404(EducationAssessment, pk=assessment_id, course=course, active=True, approved=True)
    enrollment = EducationEnrollment.objects.filter(course=course, user=request.user).exclude(status="cancelled").first()
    if enrollment and not _has_paid_course_access(course, request.user):
        enrollment = None
    if not enrollment:
        return JsonResponse({"ok": False, "error": "enrollment_required"}, status=403)
    questions = assessment.questions.all()
    return render(request, "core/education_assessment.html", {"course": course, "assessment": assessment, "questions": questions})


@login_required
def education_assessment_submit(request, slug, assessment_id):
    if request.method != "POST":
        raise Http404
    course = get_object_or_404(EducationCourse, slug=slug, active=True, approved=True)
    assessment = get_object_or_404(EducationAssessment, pk=assessment_id, course=course, active=True, approved=True)
    enrollment = EducationEnrollment.objects.filter(course=course, user=request.user).exclude(status="cancelled").first()
    if not enrollment:
        return JsonResponse({"ok": False, "error": "enrollment_required"}, status=403)
    if not _has_paid_course_access(course, request.user):
        return JsonResponse({"ok": False, "error": "purchase_required"}, status=403)
    questions = list(assessment.questions.all())
    answers = request.POST
    correct = sum(1 for q in questions if str(answers.get(f"q_{q.pk}", "")) == str(q.correct_index))
    score = round((correct / len(questions)) * 100) if questions else 0
    attempt = EducationAttempt.objects.create(
        assessment=assessment, user=request.user,
        answers={str(q.pk): answers.get(f"q_{q.pk}", "") for q in questions},
        score=score, passed=score >= assessment.passing_score,
    )
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "score": score, "passed": attempt.passed, "attempt_id": attempt.pk})
    return render(request, "core/education_assessment_result.html", {
        "course": course, "assessment": assessment, "attempt": attempt,
        "correct": correct, "total": len(questions),
    })
