import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv()
DYNATRACE_URL = os.getenv("DYNATRACE_URL")
DYNATRACE_API_TOKEN = os.getenv("DYNATRACE_API_TOKEN")
GOOGLE_CHAT_WEBHOOK_URL = os.getenv("GOOGLE_CHAT_WEBHOOK_URL")

def has_closing_comment(problem_id, dt_url, headers):
    """
    Checks if a Dynatrace problem has a comment containing the word "closed".
    This is used to manually mute notifications for a specific problem.
    """
    comments_endpoint = f"{dt_url}/api/v2/problems/{problem_id}/comments"
    try:
        response = requests.get(comments_endpoint, headers=headers)
        response.raise_for_status()
        data = response.json()
        for comment in data.get("comments", []):
            if "closed" in comment.get("content", "").lower():
                print(f"  -> Problem {problem_id} has a 'closed' comment. Skipping.")
                return True
    except requests.exceptions.RequestException as e:
        print(f"  -> Warning: Could not fetch comments for problem {problem_id}. Error: {e}", file=sys.stderr)
    return False

def extract_service_name(problem):
    """
    Extracts the first affected entity name from the problem details.
    """
    entities = problem.get("affectedEntities", [])
    if entities:
        return entities[0].get("name", "N/A")
    return "N/A"

def create_google_chat_payload(problems):
    """
    Creates a single, aggregated payload for Google Chat from a list of problems.
    """
    if not problems:
        return None

    card_widgets = []
    # Create a small section for each problem
    for problem in problems:
        service_name = extract_service_name(problem)
        problem_url = f"{DYNATRACE_URL}#problems/problemdetails;gtf=-2h;gf=all;pid={problem.get('problemId')}"
        
        widget = {
            "decoratedText": {
                "topLabel": f"{problem.get('displayId')} - {problem.get('severityLevel', 'N/A')}",
                "text": f"<b>{problem.get('title', 'No Title')}</b>\n<i>Affected Service: {service_name}</i>",
                "wrapText": True,
                "button": {
                    "text": "View in Dynatrace",
                    "onClick": {
                        "openLink": {
                            "url": problem_url
                        }
                    }
                }
            }
        }
        card_widgets.append(widget)
        # Add a divider between problems, but not after the last one
        if problem != problems[-1]:
            card_widgets.append({"divider": {}})

    # Assemble the final card payload
    payload = {
        "cardsV2": [{
            "cardId": "dynatrace_problems",
            "card": {
                "header": {
                    "title": "🚨 Dynatrace Open Problems Alert",
                    "subtitle": f"{len(problems)} active problem(s) detected.",
                    "imageUrl": "https://raw.githubusercontent.com/dynatrace/barista-icons/main/src/assets/icons/dynatrace.svg",
                    "imageType": "CIRCLE"
                },
                "sections": [{"widgets": card_widgets}]
            }
        }]
    }
    return payload

def send_notification(url, payload):
    """
    Sends the payload to the specified webhook URL.
    """
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        print("Successfully sent notification to Google Chat.")
        return True
    except requests.exceptions.RequestException as e:
        print(f"Error calling webhook: {e}", file=sys.stderr)
        return False

def get_and_process_open_problems(dt_url, dt_token):
    """
    Orchestrates the process of fetching, filtering, and returning active problems.
    """
    api_endpoint = f"{dt_url}/api/v2/problems"
    headers = {"Authorization": f"Api-Token {dt_token}"}
    
    # Request all the fields we need in a single API call for efficiency
    params = {
        "problemSelector": "status(\"OPEN\")",
        "fields": "problemId,displayId,title,severityLevel,affectedEntities",
        "pageSize": 10 # Adjust if you have more than 100 open problems
    }
    
    print("Querying Dynatrace API for open problems...")
    try:
        response = requests.get(api_endpoint, headers=headers, params=params)
        response.raise_for_status()
        all_open_problems = response.json().get("problems", [])
        
        if not all_open_problems:
            print("No open problems found.")
            return []

        print(f"Found {len(all_open_problems)} total open problem(s). Checking for 'closed' comments...")
        
        # Filter out problems that have a "closed" comment
        active_problems = [
            p for p in all_open_problems 
            if not has_closing_comment(p['problemId'], dt_url, headers)
        ]
        
        return active_problems

    except requests.exceptions.RequestException as e:
        print(f"Error connecting to Dynatrace API: {e}", file=sys.stderr)
        return []

if __name__ == "__main__":
    # Validate configuration
    if not all([DYNATRACE_URL, DYNATRACE_API_TOKEN, GOOGLE_CHAT_WEBHOOK_URL]):
        print("Error: DYNATRACE_URL, DYNATRACE_API_TOKEN, and GOOGLE_CHAT_WEBHOOK_URL must be set in .env file.", file=sys.stderr)
        sys.exit(1)

    # Get the list of problems that need to be reported
    problems_to_report = get_and_process_open_problems(DYNATRACE_URL, DYNATRACE_API_TOKEN)
    
    # Only proceed if there are problems to report
    if problems_to_report:
        print(f"\n{len(problems_to_report)} active problem(s) to report. Creating payload...")
        # Create the Google Chat message payload
        google_chat_payload = create_google_chat_payload(problems_to_report)
        
        # Send the notification
        if google_chat_payload:
            send_notification(GOOGLE_CHAT_WEBHOOK_URL, google_chat_payload)
    else:
        print("\nNo active problems to report. No notification will be sent.")
