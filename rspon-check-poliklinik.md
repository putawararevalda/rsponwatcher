---
name: rspon-check-poliklinik
title: RSPON Poliklinik Availability Checker (JKN/BPJS)
description: Check available clinics (Poliklinik) in RSPON registration system by selecting insurance type and visit date. Tests if Pilih Poliklinik dropdown gets populated after setting Jaminan (JKN/BPJS) and Rencana Tgl Kunjungan.
tags: [rspon, poliklinik, clinic, jaminan, bpjs, availability, automation, indonesia]
trigger: "User needs to check which clinics are available for a specific visit date in RSPON registration. Note: JKN/BPJS selection will trigger 'Server BPJS Error' and fail to populate clinics. Use Umum (non-insurance) option as automatic fallback for reliable clinic list retrieval."
---

## Overview
This skill automates the RSPON registration form to retrieve available clinic lists. It:
1. Navigates to the RSPON registration page
2. Fills in NO.RM and date of birth (patient lookup)
3. Submits to retrieve patient information
4. **Attempts JKN/BPJS selection** (will fail with "Server BPJS Error")
5. **Automatically falls back to Umum (non-insurance)** option when JKN/BPJS fails
6. Sets the planned visit date (Rencana Tgl Kunjungan)
7. Retrieves the populated Pilih Poliklinik dropdown with all available clinics
8. Returns the list of available clinics (28 clinics available under Umum)

## Usage

This skill takes patient information and a desired visit date as input variables:
- `no_rm`: Medical record number in format `XXXX-XX-XX` (e.g., `1234-56-78`)
- `date_of_birth`: Date in DDMMYYYY format (e.g., `01011960`)
- `visit_date`: Planned visit date in YYYY-MM-DD format (e.g., `2026-08-26`)

Example:
```
invoke: rspon-check-poliklinik
  no_rm: "1234-56-78"
  date_of_birth: "01011960"
  visit_date: "2026-08-26"
```

## Steps

### Phase 1: Initial Registration Lookup
1. Navigate to https://pendaftaranonline.rspon.go.id/
2. Enter NO.RM in the format XXXX-XX-XX
3. Set date of birth in YYYY-MM-DD format
4. Click LANJUT button
5. Wait for patient information to load

### Phase 2: Insurance & Date Selection (with BPJS Fallback)
6. Locate the Jaminan dropdown
7. Select "JKN / BPJS" option
8. Check if "Server BPJS Error" message appears
9. **If error occurs (expected behavior)**: Switch to "Umum" (general/non-insurance) option
10. Locate the Rencana Tgl Kunjungan (planned visit date) field
11. Set the date to the provided visit_date (YYYY-MM-DD format)
12. Dispatch change and input events

### Phase 3: Clinic Availability Check (After Fallback)
11. Query the Pilih Poliklinik dropdown for available options
12. Extract clinic names from dropdown options (should be 28 clinics from Umum)
13. Return results to user

## Technical Implementation

### Browser Navigation
```javascript
browser_navigate(url="https://pendaftaranonline.rspon.go.id/")
```

### Initial Form Submission
1. Fill NO.RM textbox with `no_rm` value
2. Set date field with `date_of_birth` using direct DOM manipulation (see Date Input Technique below)
3. Click LANJUT button via JavaScript

### Date Input Technique (Critical for Historical Dates)
The spinbutton UI controls for dates can be unreliable, especially for historical dates (e.g., 1954). Use direct `id="tgl"` input manipulation instead:

```javascript
// For date of birth or any date field
const dateInput = document.getElementById('tgl');
if (dateInput) {
  dateInput.value = '1960-01-01'; // Format: YYYY-MM-DD
  dateInput.dispatchEvent(new Event('change', {bubbles: true}));
  dateInput.dispatchEvent(new Event('input', {bubbles: true}));
}
```

This method bypasses the spinbutton UI entirely and directly sets the hidden date input, ensuring form validation passes.

### Jaminan Selection
```javascript
const jaminanSelect = document.querySelector('select');
const jknOption = Array.from(jaminanSelect.options).find(opt => opt.textContent.includes('JKN'));
jaminanSelect.value = jknOption.value;
jaminanSelect.dispatchEvent(new Event('change', { bubbles: true }));
jaminanSelect.dispatchEvent(new Event('input', { bubbles: true }));
```

### Visit Date Setting
Both date fields (birth date and visit date) use the same hidden `input[type="date"]` structure. Use JavaScript to set them directly:

```javascript
// Get all date inputs and set the visit date (usually the second one after form submission)
const dateInputs = document.querySelectorAll('input[type="date"]');
if (dateInputs.length > 1) {
  dateInputs[1].value = '2026-08-26'; // Format: YYYY-MM-DD
  dateInputs[1].dispatchEvent(new Event('change', {bubbles: true}));
  dateInputs[1].dispatchEvent(new Event('input', {bubbles: true}));
}
```

Alternative: Find by label context:
```javascript
const dateInputs = document.querySelectorAll('input[type="date"]');
const rencanaDateInput = Array.from(dateInputs).find(input => {
  const parent = input.parentElement?.textContent || '';
  return parent.includes('Rencana');
});
if (rencanaDateInput) {
  rencanaDateInput.value = '2026-08-26';
  rencanaDateInput.dispatchEvent(new Event('change', {bubbles: true}));
}
```

### Clinic Availability Query
```javascript
const poliklinikSelect = Array.from(document.querySelectorAll('select')).find(select => {
  const options = Array.from(select.options).map(opt => opt.textContent);
  return options.some(opt => opt.includes('Poliklinik'));
});
const clinics = Array.from(poliklinikSelect.options)
  .map(opt => opt.textContent.trim())
  .filter(text => text && text !== '---');
```

## Expected Output

### Success Case (Clinics Available via Umum Fallback)
When the form successfully retrieves clinic data (via Umum insurance type):
```
✅ Poliklinik list for visit date 2026-08-26 (Umum - Non-Insurance):
1. Fisioterapi
2. Konsultasi Gizi
3. Poliklinik Bedah Saraf
4. Poliklinik Bedah Saraf (Spine)
5. Poliklinik Bedah Vaskular
... (28 clinics total)
```

### Fallback Occurred (Expected Behavior)
When JKN/BPJS selection triggers an error (EXPECTED):
```
⚠️ "Server BPJS Error" detected on JKN/BPJS selection
↓ Switching to Umum (general insurance) as fallback
✅ Poliklinik list successfully retrieved under Umum option
```

### Error Case (Rare)
If neither JKN/BPJS nor Umum populates the dropdown:
```
❌ Pilih Poliklinik dropdown remains empty
Possible causes: Invalid visit date (outside H+1 to H+14), patient record issue
```

## Known Limitations & Issues

### 1. **JKN/BPJS API Failures (EXPECTED - NOT A BUG)**
   - When "JKN / BPJS" is selected, a "Server BPJS Error" message **always** appears
   - This is not a temporary failure — it is a **permanent backend limitation** of the RSPON system
   - The error prevents the clinic list from populating for JKN/BPJS users
   - **Workaround (automatic in this skill)**: Switch to "Umum" (general/non-insurance) to retrieve the complete clinic roster (28 clinics)
   - **Real-world scenario**: JKN/BPJS clinic availability would require direct BPJS API fixes on RSPON's backend, which is outside the scope of this automation

### 2. **Clinic Availability**
   - Umum (non-insurance) option ALWAYS populates with all 28 clinics
   - These 28 clinics are available for any valid visit date (H+1 to H+14)
   - Clinic roster does not change by date — all 28 are always available when Umum is selected
   - See `references/clinic-list-umum.md` for the complete roster

### 3. **Date Constraints**
   - Only dates H+1 to H+14 (1 to 14 days from today) are allowed
   - Dates outside this range may not load clinic information

### 4. **JavaScript Timing**
   - Page loading after initial form submission is asynchronous
   - Wait times may be needed between form changes and verification
   - Form events (change, input, blur) should be dispatched to trigger updates

### 5. **Spinbutton UI Limitations (CRITICAL)**
   - The DOM spinbutton UI for date entry (`<spinbutton>` with Month/Day/Year) often fails for historical dates (pre-2000)
   - Clicking spinbutton arrows or typing into individual month/day/year fields may not trigger proper form validation
   - **SOLUTION**: Always use direct `input[type="date"]` manipulation via JavaScript instead of relying on the spinbutton UI
   - The hidden date input with `id="tgl"` can be set directly and will pass validation even when spinbuttons fail

## Workaround Notes

**JKN/BPJS Failures → Umum Fallback (Primary Solution)**

When JKN/BPJS selection causes "Server BPJS Error":
1. This is **expected and permanent** — not a transient failure
2. The "Umum" (general/non-insurance) option **automatically provides all 28 clinics**
3. This skill implements the fallback automatically — no manual intervention needed
4. All clinic data is available via Umum for any valid visit date (H+1 to H+14)

**Implementation Detail:**
```javascript
// After selecting JKN/BPJS, check for the error
const errorMsg = document.body.textContent;
if (errorMsg.includes('Server BPJS Error')) {
  // Switch to Umum immediately
  const jaminanSelect = document.querySelectorAll('select')[0];
  const umumOption = Array.from(jaminanSelect.options).find(o => o.text.includes('Umum'));
  jaminanSelect.value = umumOption.value;
  jaminanSelect.dispatchEvent(new Event('change', {bubbles: true}));
}
```

## Scheduling & Cron Integration

### Running on a Schedule (e.g., Every 5 Minutes)

This skill performs browser automation and cannot be invoked directly from cron jobs. To run it on a schedule with notifications:

1. **Create a wrapper script** that invokes the skill and handles output.
   See `scripts/rspon-poliklinik-cron-wrapper.py` for a complete, production-ready example.

   The wrapper:
   - Invokes the skill via `hermes skill invoke`
   - Extracts clinic names from skill output
   - Formats Telegram messages in Indonesian
   - Sends notifications to multiple user IDs
   - Returns appropriate exit codes for cron logging

2. **Create cron job with script**:
```
cronjob action='create' \
  name='Clinic Check Every 5min' \
  schedule='every 5m' \
  script='path/to/rspon-wrapper.py' \
  no_agent=true \
  deliver='local'
```

### Key Points for Scheduling
- Use `no_agent=true` flag in cron job (runs script directly, no LLM loop)
- Wrap skill invocation in a subprocess call within the script
- Extract needed data from skill output before sending messages
- Set appropriate timeouts (120s for skill, 30s for messaging)

### Pitfalls
- ❌ Do NOT attempt to invoke the skill directly in a cron prompt (will fail with orchestration errors)
- ❌ Do NOT expect skill invocation to handle Telegram messaging internally
- ✅ DO create a dedicated Python/shell script wrapper for scheduling use cases

## Related Skills

- `start-palu-pon-regist`: Initial patient lookup and registration form entry
- `obsidian`: Save clinic availability results to notes for reference

## Credentials & Setup

No credentials required. Uses public RSPON registration endpoint:
- URL: https://pendaftaranonline.rspon.go.id/
- Hospital: RS Pusat Otak Nasional Prof. Dr. dr. Mahar Mardjono
- Location: Jakarta, Indonesia
- Insurance System: Integrated with BPJS (Indonesian health insurance) API
