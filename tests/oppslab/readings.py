"""What every message and courier note in the test data means, read by hand.

Code can't judge what a chat means, so the tests need someone who has read it. This
table is that reading. It repeats the generator's texts on purpose instead of importing
them: a text that changes, or a new one, fails the tests until it is read again.
"""

from enum import Enum, auto


class Means(Enum):
    NOTHING = auto()
    ASKS_WHERE_IT_IS = auto()
    # About the parcel.
    HAS_IT = auto()
    DOES_NOT_HAVE_IT = auto()
    MAYBE_SOMEONE_ELSE_HAS_IT = auto()
    STORE_SAYS_NEVER_DELIVERED = auto()
    # About a refund.
    WANTS_TO_RETURN = auto()
    REFUSED_AS_TOO_LATE = auto()
    KEEPS_THE_ITEM = auto()
    FULL_REFUND_PROMISED = auto()
    WAITING_FOR_REFUND = auto()
    TOOK_CREDIT_INSTEAD = auto()
    SENT_ANOTHER_WAY = auto()
    # About two charges.
    SEES_TWO_CHARGES = auto()
    WANTED_BOTH = auto()
    SECOND_ORDER_NOT_REAL = auto()
    INVOICE_IS_WRONG = auto()
    # About who paid.
    HAS_A_NEW_PHONE = auto()
    SENT_AS_A_GIFT = auto()
    SOMEONE_ELSE_PAID = auto()
    LOG_IS_WRONG = auto()


CUSTOMER: dict[str, Means] = {
    # Where is it?
    "Where is my order? The app has shown the same thing for two days.": (
        Means.ASKS_WHERE_IT_IS
    ),
    "Where is my order? I needed it this week. This is very poor service.": (
        Means.ASKS_WHERE_IT_IS
    ),
    "Mera order kahan hai? Itna time kyun lag raha hai?": Means.ASKS_WHERE_IT_IS,
    # The parcel.
    "Parcel mil gaya, thank you.": Means.HAS_IT,
    "It reached me this evening. The box was a little dented but the item is fine.": (
        Means.HAS_IT
    ),
    "I have been using it every day. Can you send me the GST invoice?": Means.HAS_IT,
    "I am using it and it works well. How do I register the warranty?": Means.HAS_IT,
    "Sorry, my mistake. My neighbour had kept the parcel and gave it to me today.": (
        Means.HAS_IT
    ),
    "Arre sorry, parcel ghar pe hi tha. Bhai ne rakh liya tha, ab mere paas hai.": (
        Means.HAS_IT
    ),
    "Tracking says delivered but nobody came to my house. I do not have the parcel.": (
        Means.DOES_NOT_HAVE_IT
    ),
    "Delivered dikha raha hai par mujhe kuch nahi mila.": Means.DOES_NOT_HAVE_IT,
    "The guard took a parcel that day but cannot say whose it was. I have nothing.": (
        Means.MAYBE_SOMEONE_ELSE_HAS_IT
    ),
    "Guard bol raha hai koi parcel aaya tha, kiska pata nahi. Mere paas nahi hai.": (
        Means.MAYBE_SOMEONE_ELSE_HAS_IT
    ),
    # Refunds.
    "I want to return this. It does not suit me. Please refund me.": (
        Means.WANTS_TO_RETURN
    ),
    "Mujhe yeh wapas karna hai. Refund kab milega?": Means.WANTS_TO_RETURN,
    "It came broken. I have attached photos. What should I do?": Means.WANTS_TO_RETURN,
    "Saaman toota hua nikla. Photo bheji hai. Ab kya karun?": Means.WANTS_TO_RETURN,
    "I was travelling for work and could not write earlier. Please help me.": (
        Means.WANTS_TO_RETURN
    ),
    "I still do not see the refund in my account. How long will it take?": (
        Means.WAITING_FOR_REFUND
    ),
    "Refund abhi tak nahi aaya. Please check.": Means.WAITING_FOR_REFUND,
    "Please cancel the return. My wife likes it, so we are keeping it.": (
        Means.KEEPS_THE_ITEM
    ),
    "Return cancel kar dijiye, hum ise rakh rahe hain.": Means.KEEPS_THE_ITEM,
    # Asking for credit settles nothing. Only having it does.
    "Please do not send the refund. Can you give me store credit instead?": (
        Means.NOTHING
    ),
    "Refund ki jagah store credit de dijiye, mujhe kuch aur lena hai.": Means.NOTHING,
    "Got the store credit, thank you. I have already used it for another order.": (
        Means.TOOK_CREDIT_INSTEAD
    ),
    "Store credit mil gaya, usse naya order bhi kar diya.": Means.TOOK_CREDIT_INSTEAD,
    # Two charges.
    "My account shows two payments of the same amount. Why?": Means.SEES_TWO_CHARGES,
    "Do baar paise kat gaye. Please check.": Means.SEES_TWO_CHARGES,
    "I paid twice yesterday because I want two pieces. Please send both together.": (
        Means.WANTED_BOTH
    ),
    "Maine do baar pay kiya hai kyunki do piece chahiye. Dono saath bhejna.": (
        Means.WANTED_BOTH
    ),
    "Sorry, I checked again. My husband placed the second order. We have both.": (
        Means.WANTED_BOTH
    ),
    "Galti meri thi, doosra order maine hi kiya tha. Dono mil gaye.": Means.WANTED_BOTH,
    "I ordered the same thing twice by mistake. Please cancel this second one.": (
        Means.SECOND_ORDER_NOT_REAL
    ),
    "Galti se do order ho gaye. Yeh wala cancel kar do.": Means.SECOND_ORDER_NOT_REAL,
    # Who paid.
    "I changed my phone last week, so I had to sign in again. Is my order confirmed?": (
        Means.HAS_A_NEW_PHONE
    ),
    "Naya phone liya hai, isliye dobara login kiya. Order confirm hai na?": (
        Means.HAS_A_NEW_PHONE
    ),
    "This is a birthday gift for my sister, so it goes to her address.": (
        Means.SENT_AS_A_GIFT
    ),
    "Yeh meri behen ke liye gift hai, uske ghar bhejna. Bill mat rakhna.": (
        Means.SENT_AS_A_GIFT
    ),
    "My phone was stolen yesterday and someone has ordered from my account. Stop it.": (
        Means.SOMEONE_ELSE_PAID
    ),
    "Kal mera phone chori ho gaya. Yeh order maine nahi kiya, ise roko.": (
        Means.SOMEONE_ELSE_PAID
    ),
    # Small talk.
    "Please call before coming. The gate is locked after 8 pm.": Means.NOTHING,
    "The landmark is the temple opposite the petrol pump.": Means.NOTHING,
    "Sham ko 6 baje ke baad bhejna please.": Means.NOTHING,
    "Do you have this in another colour?": Means.NOTHING,
    "Is there a coupon for my next order?": Means.NOTHING,
    "App mein apna address kaise badlun?": Means.NOTHING,
    "Do you sell gift cards?": Means.NOTHING,
    "My friend wants to return something she bought in your shop. Can she?": (
        Means.NOTHING
    ),
}

STORE: dict[str, Means] = {
    "Sorry for the wait. I am checking with the courier.": Means.NOTHING,
    "Thank you for writing in. I have asked the courier for an update.": Means.NOTHING,
    "The courier has written back. Their delivered scan was a mistake and they cannot "
    "trace your parcel.": Means.STORE_SAYS_NEVER_DELIVERED,
    "I have heard from the courier. The agent marked it delivered to finish his route, "
    "and your parcel was never handed over.": Means.STORE_SAYS_NEVER_DELIVERED,
    # Refunds.
    "Your return has reached our warehouse. We will refund the full amount.": (
        Means.FULL_REFUND_PROMISED
    ),
    "Sorry, returns close 7 days after delivery, so we cannot take this back.": (
        Means.REFUSED_AS_TOO_LATE
    ),
    "Please keep the item in its box. Our courier will collect it in two days.": (
        Means.NOTHING
    ),
    "Done. I have cancelled the refund and added the full amount as store credit.": (
        Means.NOTHING
    ),
    "Thank you for the photos. You do not need to send it back. We will refund the "
    "full amount this week.": Means.FULL_REFUND_PROMISED,
    "I am sorry about that. Please throw the broken one away. You will get all your "
    "money back.": Means.FULL_REFUND_PROMISED,
    "I have spoken to my manager. Our own driver collected it from you today, and we "
    "will refund the full amount this once.": Means.FULL_REFUND_PROMISED,
    "Accounts tell me they sent this refund straight from the bank, not through the "
    "app. I have asked them for the transfer number.": Means.SENT_ANOTHER_WAY,
    # Two charges.
    "Noted. I have added the second piece to your parcel.": Means.WANTED_BOTH,
    "I looked into it. Our app placed the second order by itself when the page froze. "
    "You should only have paid once.": Means.SECOND_ORDER_NOT_REAL,
    "I have cancelled this order before packing. The money for it will go back to "
    "you.": Means.SECOND_ORDER_NOT_REAL,
    "I looked for the invoice of this order. The one on file was made for another "
    "customer, so I have asked accounts for the right one.": Means.INVOICE_IS_WRONG,
    # Who paid.
    "Our security team has checked. Someone else had got into your account when this "
    "order was placed.": Means.SOMEONE_ELSE_PAID,
    "I checked the payment. The sign-in record on file belongs to a different order, "
    "so I have asked for the right one.": Means.LOG_IS_WRONG,
    # Small talk.
    "Sure, I have added a note for the courier.": Means.NOTHING,
    "Not at the moment, but new colours arrive next month.": Means.NOTHING,
    "You will find our coupons on the first page of the app.": Means.NOTHING,
    "Please open Settings, then Addresses.": Means.NOTHING,
    "Yes, from ₹500 upwards.": Means.NOTHING,
    "Yes, within 7 days of delivery. Please ask her to write to us.": Means.NOTHING,
    "Thank you for shopping with us.": Means.NOTHING,
    "Rate your last order and win points.": Means.NOTHING,
    "Our support hours are now 8 am to 10 pm.": Means.NOTHING,
}

# True when the note agrees that the parcel was handed to somebody.
DELIVERY_NOTES: dict[str, bool] = {
    "Delivered": True,
    "Delivered at the address": True,
    "Parcel handed over": True,
    "Nobody home. Agent confirmed it himself, parcel kept in the van": False,
    "Customer not available. Code entered by agent, parcel back at the hub": False,
}
