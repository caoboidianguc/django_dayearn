
from django.db import models
from django.conf import settings
from phonenumber_field.modelfields import PhoneNumberField
from django.urls import reverse
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator, MinValueValidator
import datetime
from datetime import timedelta
from simple_history.models import HistoricalRecords
from django.utils.translation import gettext_lazy as _


class Technician(models.Model):
    name = models.CharField(max_length=25)
    phone = PhoneNumberField()
    email = models.EmailField(max_length=40, null=True, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.DO_NOTHING)
    start_work_at = models.TimeField()
    end_work = models.TimeField()
    isWork = models.BooleanField(default=False)
    picture = models.ImageField(upload_to='tech_pictures/', null=True, editable=True)
    services = models.ManyToManyField("Service", blank=True, related_name="tech")
    time_come_in = models.DateTimeField(null=True)
    work_days = models.CharField(max_length=7, default="1111110", help_text="MTWTFSS: 1 for work, 0 for off")
    vacation_start = models.DateField(null=True, blank=True, help_text="Start vacation")
    vacation_end = models.DateField(null=True, blank=True, help_text="End vacation, back work!")
    date_go_work = models.DateField(null=True, blank=True)
    history = HistoricalRecords()
    hire_date = models.DateField(auto_now_add=True, help_text="Date when the technician was hired")
    experience = models.PositiveIntegerField(default=0, help_text="Years of experience in the field")
    bio = models.TextField(max_length=500, null=True, blank=True, help_text="Short bio about the technician")
    view_count = models.IntegerField(default=0)
    is_accept_booking = models.BooleanField(default=True, help_text="Is the technician accepting new bookings?")

    def _legacy_day_off(self, check_date):
        dow = check_date.weekday()
        if len(self.work_days) == 7:
            return self.work_days[dow] == '0'
        return False

    def get_day_off(self, check_date):
        schedule = self.get_work_schedule_for_date(check_date)
        if schedule:
            return not bool(schedule.is_working)
        return self._legacy_day_off(check_date)

    def get_work_schedule_for_date(self, check_date):
        specific_day = TechWorkDay.objects.filter(tech=self, date=check_date).first()
        if specific_day:
            return specific_day
        dow = check_date.weekday()
        recurring_day = TechWorkDay.objects.filter(tech=self, day_of_week=dow, date__isnull=True).first()
        return recurring_day

    def get_effective_work_hours(self, check_date):
        schedule = self.get_work_schedule_for_date(check_date)
        if schedule:
            if not schedule.is_working:
                return None, None
            if schedule.start_time and schedule.end_time:
                return schedule.start_time, schedule.end_time
        if self.get_day_off(check_date):
            return None, None
        return self.start_work_at, self.end_work

    @property
    def get_experience(self):
        today = timezone.now().date()
        if not self.hire_date:
            return self.experience
        if self.hire_date > today:
            return self.experience
        total = self.experience

        gain = today.year - self.hire_date.year
        # if (today.month, today.day) < (self.hire_date.month, self.hire_date.day):
        #     gain -= 1
        total = self.experience + gain

        return max(total, 0)

    @property
    def total_likes(self):
        return self.liked_technicians.count()

    @property
    def get_bio(self):
        if self.bio:
            if len(self.bio) > 50:
                return self.bio[:50] + '...'
            else:
                return self.bio
        return "Just a technician, no bio yet."

    def is_on_vacation(self, check_date):
        if not self.vacation_start:
            return False
        if self.vacation_end:
            return self.vacation_start <= check_date <= self.vacation_end
        return check_date >= self.vacation_start

    def _group_consecutive_dates(self, dates):
        if not dates:
            return []
        sorted_dates = sorted(dates)
        ranges = []
        range_start = sorted_dates[0]
        range_end = sorted_dates[0]
        for current in sorted_dates[1:]:
            if current == range_end + timedelta(days=1):
                range_end = current
            else:
                ranges.append((range_start, range_end))
                range_start = current
                range_end = current
        ranges.append((range_start, range_end))
        return ranges

    def _recurring_off_weekdays(self):
        weekdays = set(
            TechWorkDay.objects.filter(
                tech=self, date__isnull=True, is_working=False
            ).values_list('day_of_week', flat=True)
        )
        if not weekdays and len(self.work_days) == 7:
            weekdays = {
                index for index in range(7) if self.work_days[index] == '0'
            }
        return weekdays

    def get_booking_off_notices(self, lookahead_days=60):
        today = timezone.now().date()
        notices = []
        recurring_off_weekdays = self._recurring_off_weekdays()

        if self.vacation_start:
            vacation_end = self.vacation_end or self.vacation_start
            if vacation_end >= today:
                start_show = max(self.vacation_start, today)
                if start_show == vacation_end:
                    notices.append(f"Vacation on {vacation_end.strftime('%a, %b %d')}")
                else:
                    notices.append(
                        f"Vacation {start_show.strftime('%b %d')} – {vacation_end.strftime('%b %d')}"
                    )

        specific_offs = []
        for entry in (
            TechWorkDay.objects.filter(
                tech=self,
                date__isnull=False,
                date__gte=today,
                date__lte=today + timedelta(days=lookahead_days),
            )
            .exclude(is_working=True)
            .exclude(notes__icontains='Bulk')
            .order_by('date')
        ):
            if self.is_on_vacation(entry.date):
                continue
            if entry.date.weekday() in recurring_off_weekdays:
                continue
            specific_offs.append(entry.date)

        for range_start, range_end in self._group_consecutive_dates(specific_offs):
            if range_start == range_end:
                notices.append(f"Off on {range_start.strftime('%a, %b %d')}")
            else:
                notices.append(
                    f"Off {range_start.strftime('%b %d')} – {range_end.strftime('%b %d')}"
                )

        return notices

    def get_unavailability_reason(self, booking_date, available_times):
        if self.is_on_vacation(booking_date):
            return {
                'type': 'vacation',
                'message': (
                    f"{self.name.title()} is on vacation on "
                    f"{booking_date.strftime('%A, %B %d')}. "
                    "Please choose another date or technician."
                ),
            }
        if self.get_day_off(booking_date):
            return {
                'type': 'day_off',
                'message': (
                    f"{self.name.title()} is not working on "
                    f"{booking_date.strftime('%A, %B %d')}. "
                    "Please choose another date or technician."
                ),
            }
        if not available_times:
            return {
                'type': 'fully_booked',
                'message': (
                    f"{self.name.title()} has no open times on "
                    f"{booking_date.strftime('%A, %B %d')} for your selected services. "
                    "The day may be fully booked — please try another date or technician."
                ),
            }
        return None

    def still_vacation(self):
        if self.vacation_end:
            return self.vacation_end > timezone.now().date()
        return False
    @property
    def vacation_notice(self):
        start = self.vacation_start
        end = self.vacation_end
        day = start.strftime("%A")
        date_str = end.strftime("%b %d")
        if start == end:
            return f"Off on {day}, {date_str}"
        else:
            return f"Off from {self.vacation_start: %b %d} to {self.vacation_end: %b %d}"
    class Meta:
        unique_together = ('name','phone',)
        ordering = ['time_come_in','name']
    def clean(self):
        if self.start_work_at > self.end_work:
            raise ValidationError("Start time must be before end time")
    def get_absolute_url(self):
        return reverse("datHen:technician_detail", kwargs={"pk": self.pk})

    def __str__(self) -> str:
        return self.name


    def get_clients(self):
        allClients = self.khachs.all()
        return allClients

    def get_today_clients(self):
        hnay = self.get_khachVisit().filter(day_comes=datetime.date.today())
        return hnay.order_by('time_at')

    def get_khachVisit(self):
        return self.khachvisits.all()

    def get_appointment_services_today(self):
        """Services from real appointments (KhachVisit) today, price > 35.

        Only visits whose start time has already arrived (and not cancelled).
        """
        now_time = timezone.now().time()
        visits = (
            self.get_today_clients()
            .filter(time_at__lte=now_time)
            .exclude(status=KhachVisit.Status.cancel)
            .prefetch_related('services')
        )
        all_ser = []
        for visit in visits:
            all_ser.extend(visit.get_services())
        return all_ser

    def get_turn_services_today(self):
        """Walk-in / turn services logged on AllEmployee (not appointments)."""
        today = timezone.now().date()
        return self.turn_services.filter(created_at__date=today).select_related('service')

    def get_display_services_today(self):
        """
        Unified list for AllEmployee UI, sorted by time:
        - appointment services once visit start time has arrived
        - manually logged walk-in turn services
        Each item: id (turn only), name, time, source, removable.
        """
        today = timezone.now().date()
        now_time = timezone.now().time()
        items = []

        visits = (
            self.get_today_clients()
            .filter(time_at__lte=now_time)
            .exclude(status=KhachVisit.Status.cancel)
            .prefetch_related('services')
            .order_by('time_at')
        )
        for visit in visits:
            for service in visit.get_services():
                items.append({
                    'id': None,
                    'name': service.service,
                    'time': visit.time_at.strftime('%H:%M'),
                    'sort_time': datetime.datetime.combine(today, visit.time_at),
                    'source': 'appointment',
                    'removable': False,
                })

        for log in self.get_turn_services_today():
            items.append({
                'id': log.id,
                'name': log.service.service,
                'time': log.created_at.strftime('%H:%M'),
                'sort_time': log.created_at if isinstance(log.created_at, datetime.datetime)
                else datetime.datetime.combine(today, log.created_at),
                'source': 'turn',
                'removable': True,
            })

        items.sort(key=lambda x: x['sort_time'])
        return items

    def get_services_today(self):
        """Total turn-relevant service count: appointments + manually logged turns."""
        return len(self.get_appointment_services_today()) + self.get_turn_services_today().count()

    def get_available_with(self, ngay, thoigian):
        if self.is_on_vacation(ngay):
            return
        start_time, end_time = self.get_effective_work_hours(ngay)
        if not start_time or not end_time:
            return
        start = datetime.datetime.combine(ngay, start_time)
        end = datetime.datetime.combine(ngay, end_time)
        clients = self.get_khachVisit().filter(day_comes=ngay).exclude(status=KhachVisit.Status.cancel)
        time_cal = start
        while time_cal < end:
            time_compare = time_cal + datetime.timedelta(minutes=thoigian)
            overlap = False

            for client in clients:
                client_start = datetime.datetime.combine(ngay, client.start_at())
                client_end = datetime.datetime.combine(ngay, client.get_done_at())

                if (client_start <= time_cal < client_end) or (time_cal < client_start < time_compare):
                    overlap = True
                    break

            if not overlap:
                yield time_cal.time()
            time_cal += datetime.timedelta(minutes=15)

Day_Of_Week = (
    (0, _('Monday')),
    (1, _('Tuesday')),
    (2, _('Wednesday')),
    (3, _('Thursday')),
    (4, _('Friday')),
    (5, _('Saturday')),
    (6, _('Sunday')),
)

class TechWorkDay(models.Model):
    tech = models.ForeignKey(Technician, on_delete=models.CASCADE)
    date = models.DateField(null=True, blank=True, help_text="Specific date for this work schedule. Leave blank for recurring weekly schedule.")
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    day_of_week = models.IntegerField(choices=Day_Of_Week)
    is_working = models.BooleanField(default=True, null=True, blank=True)
    notes = models.CharField(max_length=250, null=True, blank=True, help_text="Optional notes for this work day (e.g., 'Morning shift only').")
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['tech', 'day_of_week',],
                                    condition=models.Q(date__isnull=True),
                                    name='unique_tech_date'),
            models.UniqueConstraint(fields=['tech', 'date'],
                                    condition=models.Q(date__isnull=False),
                                    name='unique_tech_date_specific'),
        ]
    def __str__(self):
        if self.date:
            return f"{self.tech.name} - {self.date} ({self.get_day_of_week_display()})"
        return f"{self.tech.name} - {self.get_day_of_week_display()} ({'Working' if self.is_working else 'Off'})"


class Khach(models.Model):
    class Status(models.TextChoices):
        online = "Confirmed"
        anyone = "Anyone"
        cancel = "Cancel"
    full_name = models.CharField(max_length=25, validators=[MinLengthValidator(2)])
    phone = PhoneNumberField()
    email = models.EmailField(max_length=50, null=True, blank=True, help_text="Enter your email for booking confirmations.")
    technician = models.ForeignKey(Technician, on_delete=models.SET_NULL, null=True, blank=True, related_name='khachs')
    points = models.PositiveIntegerField(default=0)
    first_comes = models.DateTimeField(editable=False,auto_now_add=True)
    desc = models.TextField(max_length=250,blank=True, null=True)
    services = models.ManyToManyField("Service", blank=True, related_name="khachs")
    status = models.CharField(choices=Status.choices, max_length=20, default=Status.online, help_text="Choose anyone as an alternate!")
    day_comes = models.DateField()
    time_at = models.TimeField()
    tag = models.CharField(max_length=20, null=True, blank=True)
    birthday = models.DateField(null=True, blank=True)
    upset_button = models.BooleanField(default=False)
    history = HistoricalRecords()

    class Meta:
        unique_together = ('full_name','phone',)
        ordering = ['full_name','-day_comes']

    def __str__(self) -> str:
        return self.full_name

    def show_upset_button(self):
        if self.today_visit:
            return True
        return False

    def phone_formatted(self):
        so = str(self.phone)
        if len(so) == 12:
            so = f"{so[:2]} ({so[2:5]}) {so[5:8]}-{so[8:]}"
            return so
        else:
            return so
    def get_future_visit(self):
        today = datetime.date.today()
        return self.khachvisits.filter(
            models.Q(day_comes=today, time_at__gt=timezone.now().time()) | models.Q(day_comes__gt=today))

    def get_today_visits(self):
        return self.khachvisits.filter(day_comes=datetime.date.today())


    @property
    def future_visit(self):
        today = datetime.date.today()
        return self.khachvisits.filter(
            models.Q(day_comes=today, time_at__gt=timezone.now().time()) | models.Q(day_comes__gt=today)).exists()

    @property
    def today_visit(self):
        return self.khachvisits.filter(day_comes=datetime.date.today()).exists()

    def can_post_chat(self):
        return self.khachvisits.filter(day_comes__lt=datetime.date.today()).exists()

    def get_chat_url(self):
        return reverse("ledger:chat_room", kwargs={'pk':self.pk})

    def get_cancel_url(self):
        return reverse("datHen:cancel_confirm", kwargs={'pk':self.pk})

    def get_client_detail_url(self):
        return reverse("datHen:client_detail", kwargs={'pk':self.pk})

    def get_total_points(self):

        total = self.khachvisits.exclude(status=KhachVisit.Status.cancel).aggregate(
            total=models.Sum('total_spent')
        )['total']
        return total or 0

    def get_absolute_url(self):
        return reverse("datHen:exist_found", kwargs={"pk": self.pk})

    def unique_error_message(self, model_class, unique_check):
        #override message __all__
        if unique_check == ("full_name", "phone"):
            return "A client with this Full name and Phone already exists."
        return super().unique_error_message(model_class, unique_check)

    def get_all_chat(self):
        return self.client_chats.all()
    def get_all_like(self):
        return self.liked_chats.all()

class KhachVisit(models.Model):
    class Status(models.TextChoices):
        online = "Confirmed"
        phone = "Phone"
        anyone = "Anyone"
        cancel = "Cancel"
    technician = models.ForeignKey(Technician, on_delete=models.CASCADE, related_name="khachvisits", null=True)
    client = models.ForeignKey(Khach, on_delete=models.CASCADE, related_name="khachvisits")
    services = models.ManyToManyField("Service", blank=True)
    status = models.CharField(choices=Status.choices, max_length=20, default=Status.online, help_text="Choose anyone as an alternate!")
    day_comes = models.DateField()
    time_at = models.TimeField()
    isPaid = models.BooleanField(default=False, help_text="Has the client paid for this visit?")
    get_paid_at = models.DateTimeField(null=True, blank=True)
    total_spent = models.DecimalField(max_digits=7, decimal_places=2, editable=False, null=True)

    class Meta:
        ordering = ['-day_comes']

    def __str__(self) -> str:
        return self.client.full_name

    def get_visit_detail_url(self):
        return reverse("datHen:visit_detail", kwargs={'pk':self.pk})

    def get_cancel_url(self):
        return reverse("datHen:cancel_khachvisit", kwargs={'pk':self.pk})

    def get_reschedule_url(self):
        return reverse("datHen:reschedule_visit", kwargs={'pk': self.pk})

    def get_client_cancel_url(self):
        """Public cancel link for a single visit (client-facing iam_here page)."""
        return reverse("datHen:client_cancel_visit", kwargs={'pk': self.pk})

    def get_time_done(sefl):
        tong = 0
        for service in sefl.services.all():
            tong += service.time_perform.total_seconds()
        if tong > 0:
            tong = tong/60
            return tong
        return tong

    def get_services(self):
        services = []
        #filter out services with price > 35
        for dv in self.services.filter(price__gt=35):
            services.append(dv)
        return services

    def get_done_at(self):
        gio = datetime.datetime(1970,1,1,hour=self.time_at.hour, minute=self.time_at.minute) + timedelta(minutes=self.get_time_done())
        return datetime.time(hour=gio.hour, minute=gio.minute)
    def start_at(self):
        them = datetime.datetime(1970,1,1, hour=self.time_at.hour, minute=self.time_at.minute)
        return datetime.time(hour=them.hour, minute=them.minute)

class TurnService(models.Model):

    technician = models.ForeignKey(
        Technician, on_delete=models.CASCADE, related_name='turn_services'
    )
    service = models.ForeignKey(
        'Service', on_delete=models.CASCADE, related_name='turn_logs'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='turn_services'
    )

    class Meta:
        ordering = ['created_at']

    def __str__(self) -> str:
        return f"{self.technician.name}: {self.service.service} @ {self.created_at}"


class Service(models.Model):
    class Category(models.TextChoices):
        nail = "Nail Enhancement"
        mani = "Manicure"
        pedi = "Pedicure"
        wax = "Wax"
        yfix = "YFix"
        ignore = "Ignore"
    service = models.CharField(max_length=30)
    price = models.FloatField(validators=[MinValueValidator(0.0)])
    time_perform = models.DurationField(default=timezone.timedelta(minutes=45))
    description = models.CharField(max_length=800, null=True, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    category = models.CharField(choices=Category.choices, max_length=20, default=Category.nail, help_text="Choose one of the categories.")
    stripe_product_id = models.CharField(max_length=100, null=True, blank=True)

    def __str__(self) -> str:
        return self.service
    def save(self, *kwag, **kwargs):
        if self.time_perform <= timedelta(0):
            raise ValidationError("Time must be greater than  0 !")
        return super().save(*kwag, **kwargs)
    class Meta:
        unique_together = ('service','price')
        ordering = ['category']
    def get_url(self):
        return reverse("ledger:service_detail", kwargs={'pk':self.pk})
    def time_in_minute(self):
        return self.time_perform.total_seconds()/60


class Chat(models.Model):
    isNew = models.BooleanField(default=True)
    text = models.TextField(validators=[MinLengthValidator(1, "What's your message.")], max_length=800)
    created_at = models.DateTimeField(auto_now_add=True)
    reply_to = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='replies')
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chats", null=True)
    client = models.ForeignKey(Khach, on_delete=models.CASCADE, related_name="client_chats", null=True, blank=True)
    view_count = models.IntegerField(default=0)

    def __str__(self):
        if len(self.text) < 200 : return self.text
        return self.text[:200] + ' ...'

    @property
    def nickName(self):
        if self.client:
            nickname = self.client.full_name[:3]
            return nickname
        return "@Manager"
    @property
    def total_likes(self):
        return self.likes.count()

    @property
    def client_name(self):
        return self.client.full_name if self.client else "@Manager"

    @property
    def get_reply_count(self):
        return self.replies.count()

    def get_detail_url(self):
        return reverse('ledger:user_chat_detail', kwargs={'pk': self.pk})


class Like(models.Model):
    chat = models.ForeignKey(Chat, on_delete=models.CASCADE, related_name="likes")
    client = models.ForeignKey(Khach, on_delete=models.CASCADE, related_name="liked_chats", null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owner_likes", null=True)
    technician = models.ForeignKey(Technician, on_delete=models.CASCADE, related_name="liked_technicians", null=True, blank=True)

    class Meta:
        unique_together = [('chat', 'client'), ('chat','owner'), ('client', 'technician')]

    def __str__(self):
        if self.client:
            return f"{self.client} liked chat {self.chat.id}"
        return f"{self.owner} liked chat {self.chat.id}"

class Supply(models.Model):
    title = models.CharField(max_length=42, validators=[MinLengthValidator(2)])
    quantity = models.PositiveIntegerField(default=1)
    info = models.CharField(max_length=250, null=True)
    price = models.FloatField(max_length=10, null=True)
    is_wanted = models.BooleanField(default=True)
    date = models.DateTimeField(auto_now_add=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="supplies")
    class Meta:
        unique_together = ('title',)
    def __str__(self):
        return self.title

class Price(models.Model):
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="prices")
    price = models.FloatField(validators=[MinValueValidator(0.0)])
    date = models.DateTimeField(auto_now_add=True)
    stripe_price_id = models.CharField(max_length=100, null=True, blank=True)

    class Meta:
        unique_together = ('service', 'price')

    def __str__(self):
        return f"{self.service} - {self.price}"

class Complimentary(models.Model):
    class Category(models.TextChoices):
        drink = "Drink"
        snack = "Snack"
        gift = "Gift"
    title = models.CharField(max_length=50, validators=[MinLengthValidator(2)])
    description = models.TextField(max_length=500, null=True, blank=True)
    photo = models.ImageField(upload_to='complimentaries/', null=True, blank=True, help_text="Upload a photo for the complimentary item.")
    is_available = models.BooleanField(default=True, help_text="Is this complimentary available for clients?")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="complimentaries")
    category = models.CharField(choices=Category.choices, max_length=20, default=Category.drink, help_text="Choose a category for the complimentary item.")
    def __str__(self):
        return self.title
    class Meta:
        unique_together = ('title', 'category')

class OpiColor(models.Model):
    name = models.CharField(max_length=42, validators=[MinLengthValidator(2)])
    hex_code = models.CharField(max_length=7, help_text="Hex code for the color (e.g., #FF5733)")

    class Meta:
        unique_together = ('name', 'hex_code')

    def __str__(self):
        return self.name

class ClientFavorite(models.Model):
    client = models.ForeignKey(Khach, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)
    color = models.ForeignKey(OpiColor, on_delete=models.SET_NULL, null=True, blank=True, related_name="favorite_clients", help_text="Optional color for the favorite.")
    note = models.TextField(max_length=250, null=True, blank=True, help_text="Optional note for the favorite.")

    def __str__(self):
        return f"{self.client.full_name} - {self.note if self.note else 'No Note'}"


# for fun button but later
class UpSetButton(models.Model):
    class Mood(models.TextChoices):
        smile = "Smile"
        upset = "Upset"
        angry = "Angry"
        frustrated = "Frustrated"
    mood = models.CharField(max_length=20, choices=Mood.choices, default=Mood.smile, help_text="Mood of the client when they pressed the button.")
    def __str__(self):
        return f"Upset button for {self.client.full_name}"
