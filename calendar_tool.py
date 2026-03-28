import os
import datetime
from zoneinfo import ZoneInfo
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CREDENTIALS_FILE = os.path.join(os.path.dirname(__file__), "credentials.json")
TOKEN_FILE = os.path.join(os.path.dirname(__file__), "token.json")


def authenticate():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
    return creds


def get_freebusy(service, emails, time_min, time_max, timezone):
    body = {
        "timeMin": time_min.isoformat(),
        "timeMax": time_max.isoformat(),
        "timeZone": timezone,
        "items": [{"id": email} for email in emails],
    }
    result = service.freebusy().query(body=body).execute()
    busy_times = {}
    for email in emails:
        busy_times[email] = result["calendars"].get(email, {}).get("busy", [])
    return busy_times


def find_free_slots(busy_times, time_min, time_max, duration_minutes, work_start, work_end, timezone):
    tz = ZoneInfo(timezone)
    slot_duration = datetime.timedelta(minutes=duration_minutes)
    step = datetime.timedelta(minutes=30)

    # Collect all busy intervals across all people
    all_busy = []
    for intervals in busy_times.values():
        for interval in intervals:
            start = datetime.datetime.fromisoformat(interval["start"].replace("Z", "+00:00"))
            end = datetime.datetime.fromisoformat(interval["end"].replace("Z", "+00:00"))
            all_busy.append((start, end))

    free_slots = []
    current = time_min

    while current + slot_duration <= time_max:
        local_time = current.astimezone(tz)

        # Check if within working hours
        if local_time.hour >= work_start and (local_time + slot_duration).astimezone(tz).hour <= work_end:
            slot_end = current + slot_duration
            conflict = any(
                not (slot_end <= busy_start or current >= busy_end)
                for busy_start, busy_end in all_busy
            )
            if not conflict:
                free_slots.append(current)

        current += step

    return free_slots


def create_event(service, title, start_time, duration_minutes, emails, timezone):
    end_time = start_time + datetime.timedelta(minutes=duration_minutes)
    event = {
        "summary": title,
        "start": {"dateTime": start_time.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end_time.isoformat(), "timeZone": timezone},
        "attendees": [{"email": email} for email in emails],
        "sendUpdates": "all",
    }
    created = service.events().insert(calendarId="primary", body=event, sendNotifications=True).execute()
    return created.get("htmlLink")


def main():
    print("=== Calendar Meeting Tool ===\n")

    # Get emails
    raw_emails = input("Enter attendee emails (comma-separated): ")
    emails = [e.strip() for e in raw_emails.split(",") if e.strip()]
    if not emails:
        print("No emails entered. Exiting.")
        return

    # Meeting title
    title = input("Meeting title (default: 'Team Meeting'): ").strip() or "Team Meeting"

    # Duration
    duration_input = input("Meeting duration in minutes (default: 60): ").strip()
    duration = int(duration_input) if duration_input.isdigit() else 60

    # Days ahead
    days_input = input("How many days ahead to search (default: 7): ").strip()
    days_ahead = int(days_input) if days_input.isdigit() else 7

    # Working hours
    work_start_input = input("Work day start hour (default: 9 for 9am): ").strip()
    work_start = int(work_start_input) if work_start_input.isdigit() else 9

    work_end_input = input("Work day end hour (default: 17 for 5pm): ").strip()
    work_end = int(work_end_input) if work_end_input.isdigit() else 17

    # Timezone
    timezone = input("Timezone (default: America/New_York): ").strip() or "America/New_York"

    # Authenticate and build service
    print("\nAuthenticating with Google...")
    creds = authenticate()
    service = build("calendar", "v3", credentials=creds)

    # Set time range
    tz = ZoneInfo(timezone)
    now = datetime.datetime.now(tz=datetime.timezone.utc)
    time_min = now
    time_max = now + datetime.timedelta(days=days_ahead)

    print("\nChecking calendars for availability...")
    busy_times = get_freebusy(service, emails, time_min, time_max, timezone)

    free_slots = find_free_slots(busy_times, time_min, time_max, duration, work_start, work_end, timezone)

    if not free_slots:
        print("\nNo available time slots found. Try expanding the search range or adjusting working hours.")
        return

    # Show top 5 options
    print(f"\nTop available time slots ({timezone}):")
    display_slots = free_slots[:5]
    for i, slot in enumerate(display_slots):
        local = slot.astimezone(ZoneInfo(timezone))
        print(f"  {i + 1}. {local.strftime('%A %B %d, %Y at %I:%M %p')}")

    choice_input = input("\nPick a slot (1-5) or press Enter to cancel: ").strip()
    if not choice_input.isdigit() or not (1 <= int(choice_input) <= len(display_slots)):
        print("Cancelled.")
        return

    chosen_slot = display_slots[int(choice_input) - 1]
    local_chosen = chosen_slot.astimezone(ZoneInfo(timezone))
    print(f"\nSelected: {local_chosen.strftime('%A %B %d, %Y at %I:%M %p')}")
    confirm = input(f"Send invite to {', '.join(emails)}? (y/n): ").strip().lower()

    if confirm == "y":
        link = create_event(service, title, chosen_slot, duration, emails, timezone)
        print(f"\nInvite sent! View event: {link}")
    else:
        print("Cancelled.")


if __name__ == "__main__":
    main()
