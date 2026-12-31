"""Everything people write in the test data. All of it is made up.

The tests hold a second copy, with the meaning of each text read by hand. A new or
changed text fails them until somebody has read it: see tests/oppslab/readings.py.
"""

WHERE_IS_IT = (
    "Where is my order? The app has shown the same thing for two days.",
    "Where is my order? I needed it this week. This is very poor service.",
    "Mera order kahan hai? Itna time kyun lag raha hai?",
)
CHECKING = (
    "Sorry for the wait. I am checking with the courier.",
    "Thank you for writing in. I have asked the courier for an update.",
)
IT_CAME = (
    "Parcel mil gaya, thank you.",
    "It reached me this evening. The box was a little dented but the item is fine.",
)
NEVER_SAW_IT = (
    "Tracking says delivered but nobody came to my house. I do not have the parcel.",
    "Delivered dikha raha hai par mujhe kuch nahi mila.",
)
WANTS_RETURN = (
    "I want to return this. It does not suit me. Please refund me.",
    "Mujhe yeh wapas karna hai. Refund kab milega?",
)
GOT_RETURN = "Your return has reached our warehouse. We will refund the full amount."
TOO_LATE = "Sorry, returns close 7 days after delivery, so we cannot take this back."
STILL_WAITING = (
    "I still do not see the refund in my account. How long will it take?",
    "Refund abhi tak nahi aaya. Please check.",
)
CHARGED_AGAIN = (
    "My account shows two payments of the same amount. Why?",
    "Do baar paise kat gaye. Please check.",
)
LIKES_IT = (
    "I have been using it every day. Can you send me the GST invoice?",
    "I am using it and it works well. How do I register the warranty?",
)
FOUND_IT = (
    "Sorry, my mistake. My neighbour had kept the parcel and gave it to me today.",
    "Arre sorry, parcel ghar pe hi tha. Bhai ne rakh liya tha, ab mere paas hai.",
)
GUARD_TOOK_SOMETHING = (
    "The guard took a parcel that day but cannot say whose it was. I have nothing.",
    "Guard bol raha hai koi parcel aaya tha, kiska pata nahi. Mere paas nahi hai.",
)
SCAN_WAS_WRONG = (
    "The courier has written back. Their delivered scan was a mistake and they cannot "
    "trace your parcel.",
    "I have heard from the courier. The agent marked it delivered to finish his route, "
    "and your parcel was never handed over.",
)

# --- Refunds ---

CREDIT_PLEASE = (
    "Please do not send the refund. Can you give me store credit instead?",
    "Refund ki jagah store credit de dijiye, mujhe kuch aur lena hai.",
)
CREDIT_ADDED = (
    "Done. I have cancelled the refund and added the full amount as store credit."
)
CREDIT_USED = (
    "Got the store credit, thank you. I have already used it for another order.",
    "Store credit mil gaya, usse naya order bhi kar diya.",
)
HOW_TO_RETURN = (
    "Please keep the item in its box. Our courier will collect it in two days."
)
KEEPS_IT = (
    "Please cancel the return. My wife likes it, so we are keeping it.",
    "Return cancel kar dijiye, hum ise rakh rahe hain.",
)
CAME_BROKEN = (
    "It came broken. I have attached photos. What should I do?",
    "Saaman toota hua nikla. Photo bheji hai. Ab kya karun?",
)
NO_NEED_TO_SEND_BACK = (
    "Thank you for the photos. You do not need to send it back. We will refund the "
    "full amount this week.",
    "I am sorry about that. Please throw the broken one away. You will get all your "
    "money back.",
)
WAS_AWAY = "I was travelling for work and could not write earlier. Please help me."
MADE_AN_EXCEPTION = (
    "I have spoken to my manager. Our own driver collected it from you today, and we "
    "will refund the full amount this once."
)
SENT_FROM_THE_BANK = (
    "Accounts tell me they sent this refund straight from the bank, not through the "
    "app. I have asked them for the transfer number."
)

# --- Two charges ---

WANTS_TWO = (
    "I paid twice yesterday because I want two pieces. Please send both together.",
    "Maine do baar pay kiya hai kyunki do piece chahiye. Dono saath bhejna.",
)
ADDED_THE_SECOND = "Noted. I have added the second piece to your parcel."
BOTH_ARE_OURS = (
    "Sorry, I checked again. My husband placed the second order. We have both.",
    "Galti meri thi, doosra order maine hi kiya tha. Dono mil gaye.",
)
APP_ORDERED_AGAIN = (
    "I looked into it. Our app placed the second order by itself when the page froze. "
    "You should only have paid once."
)
CANCEL_THE_SECOND = (
    "I ordered the same thing twice by mistake. Please cancel this second one.",
    "Galti se do order ho gaye. Yeh wala cancel kar do.",
)
CANCELLED = (
    "I have cancelled this order before packing. The money for it will go back to you."
)
INVOICE_IS_NOT_YOURS = (
    "I looked for the invoice of this order. The one on file was made for another "
    "customer, so I have asked accounts for the right one."
)

# --- Who paid ---

NEW_PHONE = (
    "I changed my phone last week, so I had to sign in again. Is my order confirmed?",
    "Naya phone liya hai, isliye dobara login kiya. Order confirm hai na?",
)
ITS_A_GIFT = (
    "This is a birthday gift for my sister, so it goes to her address.",
    "Yeh meri behen ke liye gift hai, uske ghar bhejna. Bill mat rakhna.",
)
PHONE_STOLEN = (
    "My phone was stolen yesterday and someone has ordered from my account. Stop it.",
    "Kal mera phone chori ho gaya. Yeh order maine nahi kiya, ise roko.",
)
ACCOUNT_TAKEN = (
    "Our security team has checked. Someone else had got into your account when this "
    "order was placed."
)
LOG_IS_NOT_YOURS = (
    "I checked the payment. The sign-in record on file belongs to a different order, "
    "so I have asked for the right one."
)

# --- Small talk, which decides nothing ---

WHERE_I_LIVE = (
    "Please call before coming. The gate is locked after 8 pm.",
    "The landmark is the temple opposite the petrol pump.",
    "Sham ko 6 baje ke baad bhejna please.",
)
ADDED_A_NOTE = "Sure, I have added a note for the courier."
# A customer's question and the store's reply.
QUESTIONS = (
    (
        "Do you have this in another colour?",
        "Not at the moment, but new colours arrive next month.",
    ),
    (
        "Is there a coupon for my next order?",
        "You will find our coupons on the first page of the app.",
    ),
    (
        "App mein apna address kaise badlun?",
        "Please open Settings, then Addresses.",
    ),
    ("Do you sell gift cards?", "Yes, from ₹500 upwards."),
    (
        "My friend wants to return something she bought in your shop. Can she?",
        "Yes, within 7 days of delivery. Please ask her to write to us.",
    ),
)
UPDATES = (
    "Thank you for shopping with us.",
    "Rate your last order and win points.",
    "Our support hours are now 8 am to 10 pm.",
)

# --- What couriers type when they scan a delivery ---

DELIVERED_NOTES = ("Delivered", "Delivered at the address", "Parcel handed over")
NOT_REALLY_DELIVERED = (
    "Nobody home. Agent confirmed it himself, parcel kept in the van",
    "Customer not available. Code entered by agent, parcel back at the hub",
)
