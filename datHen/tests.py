from django.test import TestCase

# Create your tests here.


from datetime import time as _time
from django.contrib.auth import get_user_model as _gum
from django.test import TestCase as _TC
from django.urls import reverse as _rev
from ledger.models import Technician as _Tech


class ScheduleDefaultTechTests(_TC):
    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.client.force_login(self.user)

    def _tech(self, name):
        return _Tech.objects.create(name=name, phone='+14045551234', owner=self.user,
                                    start_work_at=_time(9), end_work=_time(19))

    def test_quang_is_default_tech(self):
        self._tech('Anna')
        quang = self._tech('Quang')
        r = self.client.get(_rev('datHen:schedule_user'))
        self.assertEqual(r.context['form'].initial.get('technician'), quang)
        self.assertContains(r, f'<option value="{quang.pk}" selected>Quang</option>', html=True)

    def test_no_quang_means_no_default(self):
        self._tech('Anna')
        r = self.client.get(_rev('datHen:schedule_user'))
        self.assertIsNone(r.context['form'].initial.get('technician'))
        self.assertNotContains(r, 'selected>Anna')

    def test_setting_none_restores_no_default(self):
        self._tech('Quang')
        from datHen.views import ScheduleViewUser
        from unittest import mock
        with mock.patch.object(ScheduleViewUser, 'DEFAULT_TECH_NAME', None):
            r = self.client.get(_rev('datHen:schedule_user'))
        self.assertIsNone(r.context['form'].initial.get('technician'))


from datetime import date, time, timedelta, datetime
from django.urls import reverse
from ledger.models import Khach, Service, KhachVisit
from datHen.forms import DatHenForm
from datHen.hours import schedule_time_bounds, WEEKDAY_OPEN, format_ampm


def _next_weekday(start=None):
    d = start or date.today()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _next_saturday(start=None):
    d = start or date.today()
    while d.weekday() != 5:
        d += timedelta(days=1)
    return d


class ServiceChoiceMarkupTests(_TC):
    """Every service-selection page gets the scoped size class."""

    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.tech = _Tech.objects.create(
            name='Quang', phone='+14045551234', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.service = Service.objects.create(
            service='Regular Pedicure', price=30, owner=self.user,
            category=Service.Category.pedi,
        )
        self.client.force_login(self.user)

    def _session(self, **keys):
        session = self.client.session
        for k, v in keys.items():
            session[k] = v
        session.save()

    def test_new_client_service_choice_has_client_class(self):
        self._session(id=str(self.tech.pk), date=str(date.today()))
        r = self.client.get(_rev('datHen:service_choice'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'service-choices-client')
        self.assertContains(r, 'service_choices.css')
        self.assertNotContains(r, "addClass('fs-4 text-success')")

    def test_existing_client_service_choice_has_client_class(self):
        khach = Khach.objects.create(
            full_name='LINH', phone='+14045550000',
            technician=self.tech, day_comes=date.today(), time_at=_time(10, 0),
        )
        self._session(client_id=khach.pk, tech_id=self.tech.pk, date=str(date.today()))
        r = self.client.get(_rev('datHen:service_choice_exist'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'service-choices-client')
        self.assertContains(r, 'service_choices.css')

    def test_schedule_user_has_staff_class_and_time_limits(self):
        r = self.client.get(_rev('datHen:schedule_user'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'service-choices-staff')
        self.assertContains(r, 'service_choices.css')
        self.assertContains(r, 'min="09:30"')
        self.assertContains(r, 'max="19:30"')
        self.assertContains(r, 'updateScheduleTimeBounds')

    def test_visit_detail_has_staff_class(self):
        khach = Khach.objects.create(
            full_name='LINH', phone='+14045550000',
            technician=self.tech, day_comes=date.today(), time_at=_time(10, 0),
        )
        visit = KhachVisit.objects.create(
            client=khach, technician=self.tech,
            day_comes=date.today(), time_at=_time(10, 0),
        )
        visit.services.add(self.service)
        r = self.client.get(_rev('datHen:visit_detail', kwargs={'pk': visit.pk}))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'service-choices-staff')
        self.assertContains(r, 'service_choices.css')
        # Already-chosen services are checked on load so the CSS can turn them green.
        self.assertContains(r, f'value="{self.service.pk}"')
        self.assertRegex(r.content.decode(), r'checked[^>]*value="%s"|value="%s"[^>]*checked' % (self.service.pk, self.service.pk))


class ServiceChoiceCssTests(_TC):
    def test_css_turns_checked_items_green(self):
        from pathlib import Path
        from django.conf import settings
        css = (Path(settings.BASE_DIR) / 'ledger/static/css/service_choices.css').read_text()
        self.assertIn('#198754', css)
        self.assertIn('input:checked', css)
        self.assertIn('accent-color: #198754', css)
        self.assertIn('service-choices-client', css)
        self.assertIn('service-choices-staff', css)
        self.assertIn('1.5rem', css)
        self.assertIn('1.75rem', css)
        self.assertIn('margin-top: 3px', css)


class ScheduleTimeLimitTests(_TC):
    """Staff schedule times stay inside working hours plus 1 hour.

    10:00 AM is inside the window; 10:00 PM is not, so a 10pm/10am
    mix-up cannot be saved.
    """

    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.tech = _Tech.objects.create(
            name='Quang', phone='+14045551234', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.service = Service.objects.create(
            service='Regular Pedicure', price=30, owner=self.user,
            category=Service.Category.pedi,
        )

    def _data(self, day, at):
        return {
            'technician': self.tech.pk,
            'services': [self.service.pk],
            'full_name': 'Linh Test',
            'phone': '+14045550011',
            'day_comes': day.isoformat(),
            'time_at': at.strftime('%H:%M'),
            'status': Khach.Status.online,
        }

    def test_weekday_bounds_are_open_to_close_plus_one_hour(self):
        lo, hi = schedule_time_bounds(_next_weekday())
        self.assertEqual(lo, WEEKDAY_OPEN)
        self.assertEqual(lo, time(9, 30))
        self.assertEqual(hi, time(19, 30))  # 6:30 PM + 1 hour

    def test_saturday_bounds_close_plus_one_hour(self):
        lo, hi = schedule_time_bounds(_next_saturday())
        self.assertEqual(lo, time(9, 30))
        self.assertEqual(hi, time(19, 0))  # 6:00 PM + 1 hour

    def test_ten_am_is_accepted(self):
        form = DatHenForm(data=self._data(_next_weekday(), time(10, 0)))
        self.assertTrue(form.is_valid(), form.errors)

    def test_ten_pm_is_rejected(self):
        form = DatHenForm(data=self._data(_next_weekday(), time(22, 0)))
        self.assertFalse(form.is_valid())
        self.assertIn('time_at', form.errors)
        self.assertTrue(
            any('7:30 PM' in e or 'working hours' in e for e in form.errors['time_at'])
        )

    def test_weekday_edge_times(self):
        day = _next_weekday()
        self.assertTrue(DatHenForm(data=self._data(day, time(9, 30))).is_valid())
        self.assertTrue(DatHenForm(data=self._data(day, time(19, 30))).is_valid())
        self.assertFalse(DatHenForm(data=self._data(day, time(9, 29))).is_valid())
        self.assertFalse(DatHenForm(data=self._data(day, time(19, 31))).is_valid())

    def test_saturday_730pm_rejected_but_7pm_ok(self):
        day = _next_saturday()
        self.assertTrue(DatHenForm(data=self._data(day, time(10, 0))).is_valid())
        self.assertTrue(DatHenForm(data=self._data(day, time(19, 0))).is_valid())
        self.assertFalse(DatHenForm(data=self._data(day, time(19, 30))).is_valid())
        self.assertFalse(DatHenForm(data=self._data(day, time(22, 0))).is_valid())


from datHen.views import assign_overlap_lanes, _annotate_visit_lanes, _tech_column_width_rem


class AssignOverlapLanesTests(_TC):
    """Pure lane packing: overlapping ranges sit side by side, not on top."""

    def test_empty(self):
        self.assertEqual(assign_overlap_lanes([]), [])

    def test_single_uses_full_width(self):
        self.assertEqual(assign_overlap_lanes([(10, 11)]), [(0, 1)])

    def test_same_start_and_end_get_separate_lanes(self):
        # Walk-ins checked in at the same time (identical 15-min visual blocks)
        result = assign_overlap_lanes([(10 * 60, 10 * 60 + 15)] * 3)
        lanes = sorted(lane for lane, count in result)
        self.assertEqual(lanes, [0, 1, 2])
        self.assertTrue(all(count == 3 for _lane, count in result))

    def test_partial_overlap_splits_two_ways(self):
        # 10:00-11:00 and 10:30-11:30
        result = assign_overlap_lanes([(10 * 60, 11 * 60), (10 * 60 + 30, 11 * 60 + 30)])
        self.assertEqual({lane for lane, _count in result}, {0, 1})
        self.assertTrue(all(count == 2 for _lane, count in result))

    def test_touching_endpoints_can_share_a_lane(self):
        # One ends at 11:00, the next starts at 11:00 — no overlap
        result = assign_overlap_lanes([(10 * 60, 11 * 60), (11 * 60, 12 * 60)])
        self.assertEqual(result, [(0, 1), (0, 1)])

    def test_non_overlapping_clusters_stay_independent(self):
        # Two morning walk-ins, then one afternoon appointment
        result = assign_overlap_lanes([
            (10 * 60, 10 * 60 + 15),
            (10 * 60, 10 * 60 + 15),
            (14 * 60, 15 * 60),
        ])
        self.assertEqual(result[0][1], 2)
        self.assertEqual(result[1][1], 2)
        self.assertNotEqual(result[0][0], result[1][0])
        self.assertEqual(result[2], (0, 1))

    def test_chain_reuses_a_free_lane(self):
        # A 10-12, B 10-11, C 11-12: C can sit in B's lane, so only 2 columns
        result = assign_overlap_lanes([
            (10 * 60, 12 * 60),
            (10 * 60, 11 * 60),
            (11 * 60, 12 * 60),
        ])
        self.assertTrue(all(count == 2 for _lane, count in result))
        self.assertEqual(result[1][0], result[2][0])
        self.assertNotEqual(result[0][0], result[1][0])

    def test_reversed_interval_is_normalized(self):
        result = assign_overlap_lanes([(11, 10), (10, 11)])
        self.assertEqual({lane for lane, count in result}, {0, 1})
        self.assertTrue(all(count == 2 for _lane, count in result))

    def test_column_widens_when_four_or_more_lanes(self):
        self.assertEqual(_tech_column_width_rem(1), 15)
        self.assertEqual(_tech_column_width_rem(3), 15)
        self.assertEqual(_tech_column_width_rem(4), 20)
        self.assertEqual(_tech_column_width_rem(5), 25)


class DatHenOverlapViewTests(_TC):
    """The schedule board renders overlapping cards with different left offsets."""

    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.tech = _Tech.objects.create(
            name='Quang', phone='+14045551234', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.hour_service = Service.objects.create(
            service='Gel Pedicure', price=45, owner=self.user,
            category=Service.Category.pedi,
            time_perform=timedelta(minutes=60),
        )
        self.day = date.today()
        self.client.force_login(self.user)

    def _client(self, name, phone, at, status=KhachVisit.Status.anyone):
        khach = Khach.objects.create(
            full_name=name, phone=phone,
            technician=self.tech, day_comes=self.day, time_at=at,
        )
        visit = KhachVisit.objects.create(
            client=khach, technician=self.tech,
            day_comes=self.day, time_at=at, status=status,
        )
        return visit

    def test_annotate_same_time_walkins_get_three_lanes(self):
        visits = [
            self._client('Mai', '+14045550101', time(10, 0)),
            self._client('Linh', '+14045550102', time(10, 0)),
            self._client('Hoa', '+14045550103', time(10, 0)),
        ]
        self.assertEqual(_annotate_visit_lanes(visits), 3)
        self.assertEqual(sorted(v.lane_index for v in visits), [0, 1, 2])
        self.assertTrue(all(v.lane_count == 3 for v in visits))
        lefts = sorted(v.left_pct for v in visits)
        expected = sorted((i / 3) * 100.0 for i in range(3))
        self.assertEqual(lefts, expected)
        self.assertTrue(all(abs(v.width_pct - (100.0 / 3)) < 1e-9 for v in visits))

    def test_board_shows_all_same_time_walkins_side_by_side(self):
        self._client('Mai', '+14045550101', time(10, 0))
        self._client('Linh', '+14045550102', time(10, 0))
        self._client('Hoa', '+14045550103', time(10, 0))
        r = self.client.get(_rev('datHen:listHen'), {'date': self.day.isoformat()})
        self.assertEqual(r.status_code, 200)
        for name in ('Mai', 'Linh', 'Hoa'):
            self.assertContains(r, name)
        html = r.content.decode()
        # Three walk-in cards share a cluster of 3 lanes
        self.assertEqual(html.count('data-lanes="3"'), 3)
        self.assertIn('data-lane="0"', html)
        self.assertIn('data-lane="1"', html)
        self.assertIn('data-lane="2"', html)
        self.assertIn('is-overlap', html)
        self.assertIn('left: calc(', html)
        self.assertIn('width: calc(', html)

    def test_board_splits_overlapping_scheduled_appointments(self):
        first = self._client('Trang', '+14045550201', time(11, 0), status=KhachVisit.Status.phone)
        first.services.add(self.hour_service)
        second = self._client('Ngoc', '+14045550202', time(11, 30), status=KhachVisit.Status.phone)
        second.services.add(self.hour_service)
        r = self.client.get(_rev('datHen:listHen'), {'date': self.day.isoformat()})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Trang')
        self.assertContains(r, 'Ngoc')
        html = r.content.decode()
        self.assertEqual(html.count('data-lanes="2"'), 2)
        self.assertIn('data-lane="0"', html)
        self.assertIn('data-lane="1"', html)


class RescheduleVisitTests(_TC):
    """Reschedule copies a visit; the original is left in history."""

    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.tech = _Tech.objects.create(
            name='Quang', phone='+14045551234', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.other_tech = _Tech.objects.create(
            name='Anna', phone='+14045551235', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.service = Service.objects.create(
            service='Regular Pedicure', price=30, owner=self.user,
            category=Service.Category.pedi,
        )
        self.other_service = Service.objects.create(
            service='Gel Manicure', price=40, owner=self.user,
            category=Service.Category.mani,
        )
        self.original_day = date.today()
        self.khach = Khach.objects.create(
            full_name='LINH', phone='+14045550000',
            technician=self.tech, day_comes=self.original_day, time_at=_time(10, 0),
        )
        self.paid_at = datetime.now()
        self.visit = KhachVisit.objects.create(
            client=self.khach, technician=self.tech,
            day_comes=self.original_day, time_at=_time(10, 0),
            status=KhachVisit.Status.phone,
            isPaid=True,
            get_paid_at=self.paid_at,
            total_spent=30,
        )
        self.visit.services.add(self.service)
        self.url = _rev('datHen:reschedule_visit', kwargs={'pk': self.visit.pk})
        self.new_day = date.today() + timedelta(days=2)

    def _original_snapshot(self):
        self.visit.refresh_from_db()
        return {
            'day': self.visit.day_comes,
            'time': self.visit.time_at,
            'tech': self.visit.technician_id,
            'status': self.visit.status,
            'paid': self.visit.isPaid,
            'paid_at': self.visit.get_paid_at,
            'spent': self.visit.total_spent,
            'services': list(self.visit.services.order_by('id').values_list('id', flat=True)),
        }

    def test_login_is_required(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r.url)
        r = self.client.post(self.url, {
            'day_comes': self.new_day.isoformat(),
            'time_at': '14:00',
            'technician': self.tech.pk,
            'services': [self.service.pk],
        })
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r.url)
        self.assertEqual(KhachVisit.objects.filter(client=self.khach).count(), 1)

    def test_board_popup_has_remove_and_reschedule_side_by_side(self):
        self.client.force_login(self.user)
        r = self.client.get(_rev('datHen:listHen'), {'date': self.original_day.isoformat()})
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('visit-popup-actions', html)
        self.assertIn('>Remove</a>', html)
        self.assertIn('>Reschedule</a>', html)
        self.assertNotIn('Remove Appointment', html)
        self.assertIn(self.visit.get_reschedule_url(), html)
        # Both action buttons are siblings inside the same row wrapper
        actions_start = html.index('visit-popup-actions')
        actions_chunk = html[actions_start:actions_start + 400]
        self.assertLess(actions_chunk.index('>Remove</a>'), actions_chunk.index('>Reschedule</a>'))
        self.assertIn('btn-sm', actions_chunk)

    def test_form_is_prefilled_from_the_original_visit(self):
        self.client.force_login(self.user)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'service-choices-staff')
        form = r.context['form']
        self.assertEqual(form.initial['day_comes'], self.original_day)
        self.assertEqual(form.initial['time_at'], _time(10, 0))
        self.assertEqual(form.initial['technician'], self.tech)
        self.assertEqual(list(form.initial['services']), [self.service])
        self.assertContains(r, f'<option value="{self.tech.pk}" selected>')
        self.assertContains(r, f'value="{self.other_tech.pk}"')
        self.assertRegex(
            r.content.decode(),
            r'checked[^>]*value="%s"|value="%s"[^>]*checked' % (self.service.pk, self.service.pk),
        )

    def test_creates_a_new_visit_and_keeps_the_original(self):
        self.client.force_login(self.user)
        before = self._original_snapshot()
        r = self.client.post(self.url, {
            'day_comes': self.new_day.isoformat(),
            'time_at': '14:00',
            'technician': self.tech.pk,
            'services': [self.other_service.pk],
        })
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'date={self.new_day.isoformat()}', r.url)
        self.assertEqual(self._original_snapshot(), before)
        self.assertEqual(KhachVisit.objects.filter(client=self.khach).count(), 2)
        new = KhachVisit.objects.exclude(pk=self.visit.pk).get(client=self.khach)
        self.assertEqual(new.day_comes, self.new_day)
        self.assertEqual(new.time_at, _time(14, 0))
        self.assertEqual(new.technician, self.tech)
        self.assertEqual(list(new.services.all()), [self.other_service])
        self.assertFalse(new.isPaid)
        self.assertIsNone(new.get_paid_at)
        self.assertEqual(new.status, KhachVisit.Status.phone)
        self.assertEqual(float(new.total_spent), 40)

    def test_can_change_technician_on_the_new_visit(self):
        self.client.force_login(self.user)
        before = self._original_snapshot()
        r = self.client.post(self.url, {
            'day_comes': self.new_day.isoformat(),
            'time_at': '14:00',
            'technician': self.other_tech.pk,
            'services': [self.other_service.pk],
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self._original_snapshot(), before)
        new = KhachVisit.objects.exclude(pk=self.visit.pk).get(client=self.khach)
        self.assertEqual(new.technician, self.other_tech)
        self.assertEqual(self.visit.technician, self.tech)
        board = self.client.get(_rev('datHen:listHen'), {'date': self.new_day.isoformat()})
        self.assertEqual(board.status_code, 200)
        html = board.content.decode()
        # New visit sits in the chosen tech's column so overlap/lane packing uses that tech
        def lane_html(tech):
            start = html.index(f'id="lane_tech_{tech.pk}"')
            nxt = html.find('class="tech-column"', start + 1)
            end = nxt if nxt != -1 else len(html)
            return html[start:end]
        self.assertIn(f'id="client_{new.pk}"', lane_html(self.other_tech))
        self.assertNotIn(f'id="client_{new.pk}"', lane_html(self.tech))
        self.assertIn(f'id="client_{new.pk}"', html)
        # Original day still shows the kept visit under the original tech
        old_board = self.client.get(_rev('datHen:listHen'), {'date': self.original_day.isoformat()})
        self.assertContains(old_board, f'id="client_{self.visit.pk}"')
        self.assertContains(old_board, f'id="lane_tech_{self.tech.pk}"')

    def test_late_time_is_rejected_and_nothing_is_created(self):
        self.client.force_login(self.user)
        r = self.client.post(self.url, {
            'day_comes': self.new_day.isoformat(),
            'time_at': '22:00',
            'technician': self.tech.pk,
            'services': [self.service.pk],
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(KhachVisit.objects.filter(client=self.khach).count(), 1)
        self.assertTrue(r.context['form'].errors.get('time_at'))


from unittest import mock as _mock


class ClientBookingLeadTimeTests(_TC):
    """Online clients booking for today must pick a time at least 60 minutes ahead."""

    TODAY = date(2026, 12, 16)  # a Wednesday
    NOW = datetime(2026, 12, 16, 14, 45)

    def setUp(self):
        self.user = _gum().objects.create_user(username='staff', password='pw12345!x')
        self.tech = _Tech.objects.create(
            name='Quang', phone='+14045551234', owner=self.user,
            start_work_at=_time(9, 30), end_work=_time(18, 30),
        )
        self.service = Service.objects.create(
            service='Regular Pedicure', price=30, owner=self.user,
            category=Service.Category.pedi,
        )
        patcher = _mock.patch('datHen.views._shop_now', return_value=self.NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _session(self, day, exist_client=None):
        session = self.client.session
        if exist_client is None:
            session['id'] = str(self.tech.pk)
        else:
            session['client_id'] = exist_client.pk
            session['tech_id'] = str(self.tech.pk)
        session['date'] = str(day)
        session['service_ids'] = [self.service.pk]
        session.save()

    def _options(self, html):
        import re
        return re.findall(r'<option value="(\d\d:\d\d)">', html)

    def _get(self, day, exist=False):
        name = 'datHen:third_step_exist' if exist else 'datHen:third_step'
        r = self.client.get(_rev(name), {'dichvu': self.service.pk})
        self.assertEqual(r.status_code, 200)
        return self._options(r.content.decode())

    def _post(self, time_at, exist=False):
        if exist:
            return self.client.post(_rev('datHen:third_step_exist'), {
                'time_at': time_at, 'status': 'Confirmed', 'technician': self.tech.pk,
            })
        return self.client.post(_rev('datHen:third_step'), {
            'time_at': time_at, 'full_name': 'Lead Test', 'phone': '4045550199',
            'status': 'Confirmed', 'technician': self.tech.pk,
        })

    def test_today_hides_slots_less_than_60_minutes_ahead(self):
        self._session(self.TODAY)
        options = self._get(self.TODAY)
        self.assertTrue(options)
        self.assertEqual(options[0], '15:45')
        for hidden in ('14:45', '15:00', '15:15', '15:30'):
            self.assertNotIn(hidden, options)

    def test_today_existing_client_flow_hides_same_slots(self):
        khach = Khach.objects.create(
            full_name='LINH', phone='+14045550000',
            technician=self.tech, day_comes=self.TODAY, time_at=_time(10, 0),
        )
        self._session(self.TODAY, exist_client=khach)
        options = self._get(self.TODAY, exist=True)
        self.assertTrue(options)
        self.assertEqual(options[0], '15:45')

    def test_today_post_under_60_minutes_is_rejected(self):
        self._session(self.TODAY)
        r = self._post('15:30')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'at least 60 minutes from now')
        self.assertFalse(KhachVisit.objects.filter(day_comes=self.TODAY, time_at=_time(15, 30)).exists())

    def test_today_post_in_the_past_is_rejected(self):
        self._session(self.TODAY)
        self._post('10:00')
        self.assertFalse(KhachVisit.objects.filter(day_comes=self.TODAY, time_at=_time(10, 0)).exists())

    def test_today_existing_client_post_under_60_minutes_is_rejected(self):
        khach = Khach.objects.create(
            full_name='LINH', phone='+14045550000',
            technician=self.tech, day_comes=self.TODAY, time_at=_time(10, 0),
        )
        self._session(self.TODAY, exist_client=khach)
        r = self._post('15:00', exist=True)
        self.assertContains(r, 'at least 60 minutes from now')
        self.assertFalse(KhachVisit.objects.filter(day_comes=self.TODAY, time_at=_time(15, 0)).exists())

    def test_today_post_exactly_60_minutes_ahead_is_allowed(self):
        self._session(self.TODAY)
        r = self._post('15:45')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(KhachVisit.objects.filter(day_comes=self.TODAY, time_at=_time(15, 45)).exists())

    def test_future_day_is_unaffected(self):
        tomorrow = self.TODAY + timedelta(days=1)
        self._session(tomorrow)
        options = self._get(tomorrow)
        self.assertEqual(options[0], '09:30')
        r = self._post('10:00')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(KhachVisit.objects.filter(day_comes=tomorrow, time_at=_time(10, 0)).exists())

    def test_late_night_leaves_no_same_day_slots(self):
        from datHen.views import _client_booking_too_soon
        with _mock.patch('datHen.views._shop_now', return_value=datetime(2026, 12, 16, 23, 30)):
            self.assertTrue(_client_booking_too_soon(self.TODAY, _time(23, 45)))
            self.assertFalse(_client_booking_too_soon(self.TODAY + timedelta(days=1), _time(9, 30)))

    def test_shop_now_uses_new_york_time(self):
        from django.conf import settings
        self.assertEqual(settings.TIME_ZONE, 'America/New_York')
