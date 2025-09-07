import os
import sys
import requests
from dotenv import load_dotenv
from datetime import datetime

load_dotenv()
DYNATRACE_URL = os.getenv("DYNATRACE_URL")
DYNATRACE_API_TOKEN = os.getenv("DYNATRACE_API_TOKEN")
GOOGLE_CHAT_WEBHOOK_URL = os.getenv("GOOGLE_CHAT_WEBHOOK_URL")

def log_message(message, is_error=False):
    """Prints a message to the console with a timestamp."""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_entry = f"[{timestamp}] {message}"
    
    if is_error:
        print(log_entry, file=sys.stderr)
    else:
        print(log_entry)

def has_closing_comment(problem_id, dt_url, headers):
    """Checks if a Dynatrace problem has a comment containing the word "closed"."""
    comments_endpoint = f"{dt_url}/api/v2/problems/{problem_id}/comments"
    try:
        response = requests.get(comments_endpoint, headers=headers)
        response.raise_for_status()
        data = response.json()
        for comment in data.get("comments", []):
            if "closed" in comment.get("content", "").lower():
                log_message(f"  -> Problem {problem_id} has a 'closed' comment. Skipping.")
                return True
    except requests.exceptions.RequestException as e:
        log_message(f"  -> Warning: Could not fetch comments for problem {problem_id}. Error: {e}", is_error=True)
    return False

def extract_service_name(problem):
    """Extracts the first affected entity name from the problem details."""
    entities = problem.get("affectedEntities", [])
    if entities:
        return entities[0].get("name", "N/A")
    return "N/A"

def create_google_chat_payload(problems, total_open_count):
    """Creates an aggregated payload for Google Chat with total problem context."""
    if not problems:
        return None
    
    card_widgets = []
    for i, problem in enumerate(problems):
        service_name = extract_service_name(problem)
        # Added .rstrip('/') to handle URLs with or without a trailing slash
        dt_url = DYNATRACE_URL or ""
        problem_url = f"{dt_url.rstrip('/')}/#problems/problemdetails;gtf=-2h;gf=all;pid={problem.get('problemId')}"
        
        widget = {
            "decoratedText": {
                "topLabel": f"<b>{problem.get('displayId')}</b> | {problem.get('severityLevel', 'N/A')}",
                "text": f"<b>{problem.get('title', 'No Title')}</b>\n<i>Affected Service: {service_name}</i>",
                "wrapText": True,
                "button": {"text": "View in Dynatrace", "onClick": {"openLink": {"url": problem_url}}}
            }
        }
        card_widgets.append(widget)
        if i < len(problems) - 1:
            card_widgets.append({"divider": {}})
            
    subtitle_text = f"{len(problems)} of {total_open_count} total open problem(s) require attention."

    payload = {
        "cardsV2": [{
            "cardId": "dynatrace_problems",
            "card": {
                "header": {
                    "title": "🚨 Dynatrace Open Problems Alert",
                    "subtitle": subtitle_text,
                    "imageUrl": "https://raw.githubusercontent.com/dynatrace/barista-icons/main/src/assets/icons/dynatrace.svg",
                    "imageType": "CIRCLE"
                },
                "sections": [{"widgets": card_widgets}]
            }
        }]
    }
    return payload

def send_notification(url, payload):
    """Sends the payload to the specified webhook URL."""
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        log_message("Successfully sent notification to Google Chat.")
        return True
    except requests.exceptions.RequestException as e:
        log_message(f"Error calling webhook: {e}", is_error=True)
        return False

def get_and_process_open_problems(dt_url, dt_token):
    """
    Fetches ALL open problems using pagination, filters them, and returns active ones.
    Returns a tuple: (list_of_active_problems, total_problem_count)
    """
    headers = {"Authorization": f"Api-Token {dt_token}"}
    next_page_key = f"{dt_url}/api/v2/problems"
    params = {
        "problemSelector": "status(\"OPEN\")",
        "fields": "problemId,displayId,title,severityLevel,affectedEntities",
        "pageSize": 10 
    }
    
    all_open_problems = []
    total_count = 0
    
    log_message("Querying Dynatrace API for open problems...")
    try:
        while next_page_key:
            response = requests.get(next_page_key, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()
            
            # Params are only needed for the first request
            params = {}

            all_open_problems.extend(data.get("problems", []))
            
            if total_count == 0:
                total_count = data.get("totalCount", 0)
            
            next_page_key = data.get("nextPageKey")
            if next_page_key:
                log_message(f"  -> Fetched {len(all_open_problems)} of {total_count} problems. Fetching next page...")

        if not all_open_problems:
            log_message("No open problems found.")
            return [], 0

        log_message(f"Successfully fetched all {total_count} open problem(s). Checking for 'closed' comments...")
        
        active_problems = [
            p for p in all_open_problems 
            if not has_closing_comment(p['problemId'], dt_url, headers)
        ]
        
        return active_problems, total_count

    except requests.exceptions.RequestException as e:
        log_message(f"Error connecting to Dynatrace API: {e}", is_error=True)
        return [], 0

# --- Main Execution Block ---
if __name__ == "__main__":
    log_message("--- Script execution started ---")
    
    if not all([DYNATRACE_URL, DYNATRACE_API_TOKEN, GOOGLE_CHAT_WEBHOOK_URL]):
        log_message("Error: DYNATRACE_URL, DYNATRACE_API_TOKEN, and GOOGLE_CHAT_WEBHOOK_URL must be set in .env file.", is_error=True)
        sys.exit(1)

    # MODIFIED: Unpacks two values now
    problems_to_report, total_problems_found = get_and_process_open_problems(DYNATRACE_URL, DYNATRACE_API_TOKEN)
    
    if problems_to_report:
        log_message(f"{len(problems_to_report)} of {total_problems_found} problems require reporting. Creating payload...")
        # MODIFIED: Passes the total count to the payload function
        google_chat_payload = create_google_chat_payload(problems_to_report, total_problems_found)
        
        if google_chat_payload:
            send_notification(GOOGLE_CHAT_WEBHOOK_URL, google_chat_payload)
            
    # MODIFIED: Added logic for when problems exist but are all muted
    elif total_problems_found > 0:
        log_message(f"Found {total_problems_found} open problems, but all were muted with a 'closed' comment. No notification sent.")
    else:
        log_message("No active problems to report. No notification will be sent.")
        
    log_message("--- Script execution finished ---")