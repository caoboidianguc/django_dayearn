from typing import Any
from django import forms
from datetime import timedelta, date
from ledger.models import Khach, Service, Technician, KhachVisit
from datHen.hours import schedule_time_bounds, format_ampm
from phonenumber_field.formfields import PhoneNumberField
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Row, Field, Div, Column
from django.core.exceptions import ValidationError


service_queryset = Service.objects.exclude(service__in=["tax","skip"])

class ChonNgay(forms.widgets.DateInput):
    input_type = 'date'
    input_formats= "%Y-%m-%d"

class DatePickerInput(forms.Form):
    date = forms.DateField(
        widget=ChonNgay(),
        label=""
        )

#date format is yyyy-mm-dd
# time is 24h
class DatHenForm(forms.ModelForm):
    def __init__(self, *args,**kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            choice for choice in self.fields['status'].choices if choice[0] != Khach.Status.cancel
        ]
    day_comes = forms.DateField(
        widget=ChonNgay(attrs={'min': date.today()}),
        label="Please Pick a date"
        )

    time_at = forms.TimeField(
        input_formats=["%H:%M"],
        widget=ChonNgay(attrs={
            "type": "time",
            "min": "09:30",
            "max": "19:30",
            })
        )
    phone = PhoneNumberField(widget=forms.TextInput(
                        attrs={'placeholder': 'Search by Phone Number'}),
                        label="")

    services = forms.ModelMultipleChoiceField(queryset=service_queryset ,widget=forms.CheckboxSelectMultiple())

    full_name = forms.CharField(
        label="",
        widget=forms.TextInput(
        attrs={
            'placeholder': 'Full Name'
        }
    ))
    technician = forms.ModelChoiceField(queryset=Technician.objects.all(), required=True, label="Technician")

    def clean(self):
        cleaned_data = super().clean()
        full_name = self.cleaned_data.get('full_name')
        phone = self.cleaned_data.get('phone')
        if full_name and phone:
            existing_client = Khach.objects.filter(full_name=full_name, phone=phone).first()
            if existing_client:
                cleaned_data['existing_client'] = existing_client
            else:
                cleaned_data['existing_client'] = None
        time_at = cleaned_data.get('time_at')
        day_comes = cleaned_data.get('day_comes')
        if time_at:
            min_t, max_t = schedule_time_bounds(day_comes)
            if time_at < min_t or time_at > max_t:
                self.add_error(
                    'time_at',
                    "Please pick a time between "
                    f"{format_ampm(min_t)} and {format_ampm(max_t)} "
                    "(working hours plus 1 hour).",
                )
        return cleaned_data
    def validate_unique(self):
        if self.cleaned_data.get('existing_client'):
            return
        return super().validate_unique()

    class Meta:
        model = Khach
        fields = ['technician', 'services', 'full_name', 'phone', 'day_comes', 'time_at', 'status']

class UserExistClientForm(forms.ModelForm):
    class Meta:
        model = Khach
        fields = ['phone']

class ExistClientForm(forms.ModelForm):
    class Meta:
        model = Khach
        fields = ['full_name','phone']



class DateForm(forms.ModelForm):
    def clean_day_comes(self):
        date = super().clean()
        date = self.cleaned_data["day_comes"]
        if date.weekday() == 6:
            raise ValidationError("Sunday is walkin")
        return date
    class Meta:
        model=Khach
        fields = ['day_comes']

    day_comes = forms.DateField(
        widget=ChonNgay(attrs={'min': date.today()}),
        label="Please Pick a date"
        )



class ThirdForm(forms.ModelForm):

    class Meta:
        model=Khach
        fields = ['time_at','full_name', 'phone', 'email', 'status','technician']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            choice for choice in self.fields['status'].choices if choice[0] != Khach.Status.cancel
        ]
        self.fields['technician'].widget = forms.HiddenInput()
        self.fields['technician'].required = False

    email = forms.CharField(
        label="Email",
        required=False,
        widget=forms.widgets.EmailInput(attrs={'placeholder':'For booking confirmations'}))

    phone = PhoneNumberField(widget=forms.TextInput(
                        attrs={'placeholder': 'Phone Number'}),
                        label="")


    full_name = forms.CharField(
        label="",
        min_length = 2,
        widget=forms.TextInput(
        attrs={
            'placeholder': 'Full Name'
        }
    ))

    def clean(self):
        cleaned_data = super().clean()
        full_name = cleaned_data.get('full_name')
        phone = cleaned_data.get('phone')
        if full_name:
            cleaned_data['full_name'] = str(full_name).upper().strip()
        if cleaned_data.get('full_name') and phone:
            existing_client = Khach.objects.filter(
                full_name=cleaned_data['full_name'],
                phone=phone,
            ).first()
            cleaned_data['existing_client'] = existing_client
        else:
            cleaned_data['existing_client'] = None
        return cleaned_data
    def validate_unique(self):
        if self.cleaned_data.get('existing_client'):
            return
        return super().validate_unique()


class ThirdFormExist(forms.ModelForm):
    class Meta:
        model=Khach
        fields = ['time_at', 'email', 'status','technician']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            choice for choice in self.fields['status'].choices if choice[0] != Khach.Status.cancel
        ]
        self.fields['technician'].widget = forms.HiddenInput()
        self.fields['technician'].required = False

    email = forms.CharField(
        label="Email",
        required=False,
        widget=forms.widgets.EmailInput(attrs={'placeholder':'For booking confirmations'}))

class ServicesChoiceForm(forms.Form):
    dichvu = forms.ModelMultipleChoiceField(queryset=service_queryset.order_by('category'),
                                              widget=forms.CheckboxSelectMultiple,
                                              label = "")

class KhachDetailForm(forms.ModelForm):
    class Meta:
        model = Khach
        fields = ['tag','desc','email','full_name','phone']

class VisitForm(forms.ModelForm):
    class Meta:
        model = KhachVisit
        fields = ['technician','time_at' ,'services',]

    time_at = forms.TimeField(
        widget=forms.TimeInput(attrs={
            "type":"time",
            'class':'form-control',
        }), label="Time of Visit"
        )
    services = forms.ModelMultipleChoiceField(queryset=service_queryset ,widget=forms.CheckboxSelectMultiple())


class RescheduleVisitForm(forms.Form):
    day_comes = forms.DateField(
        widget=ChonNgay(attrs={'min': date.today()}),
        label="Please Pick a date"
    )
    technician = forms.ModelChoiceField(
        queryset=Technician.objects.all(),
        required=True,
        label="Technician",
    )
    time_at = forms.TimeField(
        input_formats=["%H:%M"],
        widget=forms.TimeInput(attrs={
            "type": "time",
            "min": "09:30",
            "max": "19:30",
            "class": "form-control",
        }, format="%H:%M"),
        label="Time of Visit"
    )
    services = forms.ModelMultipleChoiceField(
        queryset=service_queryset,
        widget=forms.CheckboxSelectMultiple(),
    )

    def clean(self):
        cleaned_data = super().clean()
        time_at = cleaned_data.get('time_at')
        day_comes = cleaned_data.get('day_comes')
        if day_comes and day_comes < date.today():
            self.add_error('day_comes', "Please pick today or a future date.")
        if time_at:
            min_t, max_t = schedule_time_bounds(day_comes)
            if time_at < min_t or time_at > max_t:
                self.add_error(
                    'time_at',
                    "Please pick a time between "
                    f"{format_ampm(min_t)} and {format_ampm(max_t)} "
                    "(working hours plus 1 hour).",
                )
        return cleaned_data
