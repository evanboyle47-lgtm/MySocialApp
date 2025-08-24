import os #file handling
from flask import Flask, render_template, request, url_for, flash, redirect, session, g, jsonify #import Flask from flask module
from flask_sqlalchemy import SQLAlchemy #for SQLALchemy
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash #password hashing
from werkzeug.utils import secure_filename #secure file name
from flask_moment import Moment #for time
from sqlalchemy.orm import joinedload, selectinload, subqueryload
import math
from collections import defaultdict
from sqlalchemy import or_, and_, CheckConstraint, text, not_
import json
import re 
import stripe #for pip isntall stripe
from dateutil.relativedelta import relativedelta
from PIL import Image
from flask_migrate import Migrate

app = Flask(__name__) #create instance of Flask class   

#---Database Configuration---
# Use a different connection string for Google App Engine
db_user = "root" # Your database user
db_pass = os.environ.get('DB_PASS')  # Get the password from the environment variable
db_name = "my_social_app_db2" # The name of the database you created
cloud_sql_connection_name = "my-social-app-4h2k3b1u:us-east1:my-social-app-db" # e.g. my-project-id:us-central1:my-instance

print(f"DB_PASS environment variable value: {db_pass}")

app.config['SQLALCHEMY_DATABASE_URI'] = 'mysql+pymysql://{}:{}@/{}?unix_socket=/cloudsql/{}'.format(
    db_user, db_pass, db_name, cloud_sql_connection_name)

#disables a feature that signals app every time a change is about to be made in the database
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

#secret key for sessions (REQUIRED FOR FLASK SESSIONS TO WORK SECURELY)
app.config['SECRET_KEY'] = '2f4a991fe93fffac106983a172bd20084899723fc0008d3d'

#define the folder where uploaded files will be stored
POST_MEDIA_FOLDER = 'static/uploads'
app.config['POST_MEDIA_FOLDER'] = POST_MEDIA_FOLDER

PROFILE_PICS_FOLDER = 'static/profile_pics'
app.config['PROFILE_PICS_FOLDER'] = PROFILE_PICS_FOLDER

#define allowed file extensions for security
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'mp4', 'mov', 'avi'} #example extensions
app.config['ALLOWED_EXTENSIONS'] = ALLOWED_EXTENSIONS

#Stripe Configuration
app.config['STRIPE_PUBLISHABLE_KEY'] = 'pk_test_51RpwyY17ztolc2v4KvJb04zaLFXUoIuR2gosiohkI6vyr6Cs1zz2Yjxpt10HGmZbm7H51rkjHES1ucJMVr1eN94r00RaIylhAC' # Replace with your test key
app.config['STRIPE_SECRET_KEY'] = 'sk_test_51RpwyY17ztolc2v46um9W2LVlDssYBQd6d6nicXitsxHZEjkCnovzpJR7eXxm0hMe5CDdiYDzK5Amqan6yL7nomq008tWZFNu4'     # Replace with your test key
app.config['STRIPE_WEBHOOK_SECRET'] = 'whsec_7ybAdPWGfUglXKXRbKhk6g7PbmHNr6J3' # Set this later for webhook security
app.config['VERIFIED_PRICE_ID'] = 'price_1Rpx5L17ztolc2v4AiicwIb2'           # Replace with the Price ID you copied from Stripe

stripe.api_key = app.config['STRIPE_SECRET_KEY']

#ensure both folders exists when app starts up
if not os.path.exists(POST_MEDIA_FOLDER):
    os.makedirs(POST_MEDIA_FOLDER)
#same thing from above    
if not os.path.exists(PROFILE_PICS_FOLDER):
    os.makedirs(PROFILE_PICS_FOLDER)    

#create SQLALchemy database instance
db = SQLAlchemy(app)
moment = Moment(app)
migrate = Migrate(app, db)

#make 'len' available as a global function in jinja2 template
app.jinja_env.globals.update(len=len)

#allowed file name
def allowed_file(filename):
    return '.' in filename and \
        filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']

#follower association table
followers = db.Table('followers',
    db.Column('follower_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('followed_id', db.Integer, db.ForeignKey('user.id'))
)

#user table database model
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(20), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    profile_picture = db.Column(db.String(100), nullable=True, default='default.jpg')
    biography = db.Column(db.Text, nullable=True)
    date_joined = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)    
    posts = db.relationship('Post', backref='author', lazy='dynamic')
    password_hash = db.Column(db.String(128), nullable=False) # Stores the hashed password
    
    #Verification Status
    is_verified = db.Column(db.Boolean, nullable=False, default=False)
    #Store Stripe Customer ID
    stripe_customer_id = db.Column(db.String(50), unique=True, nullable=True)
    
    #follower relationships
    following = db.relationship(
        'User', 
        secondary=followers,
        primaryjoin=(followers.c.follower_id == id),
        secondaryjoin=(followers.c.followed_id == id),
        backref=db.backref('followers', lazy='subquery'),
        lazy='subquery'
    )
    
    #get all likes made by user
    likes = db.relationship('Like', backref='user', lazy='dynamic')
    
    #group chat relationship for user
    group_chats = db.relationship(
        'GroupChat',
        secondary='group_membership',
        back_populates='members',
        lazy='dynamic'
    )
    
    #check if user has liked a specific post
    def has_liked(self, post):
        #check if there's a 'like' entry linking this user to the given post
        return self.likes.filter_by(post_id=post.id).first() is not None
    
    #this is how the object is printed
    def __repr__(self):
        return f"User('{self.username}', '{self.email}')"
    
    #helper methods for following
    def follow(self, user):
        if not self.is_following(user):
            self.following.append(user)
            db.session.add(self) #ensure user content is self
            
    def unfollow(self, user):
        if self.is_following(user):
            self.following.remove(user)
            #db.session.add(self)
            
    def is_following(self, user):
        # Now that self.following is an InstrumentedList (due to lazy='subquery'), iterate through it
        for followed_user_obj in self.following:
            if followed_user_obj.id == user.id:
                return True
        return False   
            
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)  
    
    #helper method to check if a user has saved a specific post
    def has_saved_post(self, post):
        # This will use the 'saved_posts_collection' backref from SavedPost model
        return self.saved_posts_collection.filter_by(post_id=post.id).first() is not None

    # Helper method to check if current_user has blocked another user
    def is_blocking(self, user):
        # Now that self.blocking_users is an InstrumentedList, iterate through it
        for block_relation in self.blocking_users:
            if block_relation.blocked_id == user.id:
                return True
        return False

    # Helper method to check if current_user is blocked by another user
    def is_blocked_by(self, user):
        # Now that self.blocked_by_users is an InstrumentedList, iterate through it
        for block_relation in self.blocked_by_users:
            if block_relation.blocker_id == user.id:
                return True
        return False

#post table database model (for social media posts)
class Post(db.Model):
    id = db.Column(db.Integer,primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    date_posted = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    content = db.Column(db.Text, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False) #foreign key to user
    
    media = db.relationship('PostMedia', backref='post', lazy='subquery', cascade='all, delete-orphan')
    
    #get all like for a post
    likes = db.relationship('Like', backref='post', lazy='subquery', cascade='all, delete-orphan')
    
    #comments relationship
    comments = db.relationship('Comment', backref='commented_post', lazy='subquery', cascade='all, delete-orphan')
    
    def __repr__(self):
        return f"Post('{self.title}', '{self.date_posted}')"
    
class PostMedia(db.Model):
    __tablename__ = 'post_media'
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(50), nullable=False) # 'image' or 'video'
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)

    def __repr__(self):
        return f"PostMedia('{self.filename}', '{self.file_type}')"    

class Like(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow) #when the like occurred 
    
    #this makes sure a user can only like a specific post once
    __table_args__ = (db.UniqueConstraint('user_id', 'post_id', name='_user_post_uc'),)

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, index=True, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)

    #relationships to easily access the author and the post
    author = db.relationship('User', backref='comments')
    post = db.relationship('Post', overlaps="commented_post,comments")

    def has_user_liked(self, user):
        for like in self.likes:
            if like.user_id == user.id:
                return True
        return False    

    def __repr__(self):
        return f"Comment('{self.content[:20]}...', by={self.user_id}, on_post={self.post_id})"

class CommentLike(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    comment_id = db.Column(db.Integer, db.ForeignKey('comment.id'), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    
    #this ensures a user can only like a specific comment once
    __table_args__ = (db.UniqueConstraint('user_id', 'comment_id', name='_user_comment_uc'),)
    
    #relationships to easily access the user who liked it and the comment itself
    user = db.relationship('User', backref='comment_likes')
    comment = db.relationship('Comment', backref=db.backref('likes', lazy='subquery'))

    def __repr__(self):
        return f"CommentLike(user_id{self.user_id}, comment_id={self.comment_id})"

class GroupMembership(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), primary_key=True)
    group_id = db.Column(db.Integer, db.ForeignKey('group_chat.id'), primary_key=True)
    joined_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    #last read
    last_read_timestamp = db.Column(db.DateTime, nullable=True)
    
    #relationships to user and GroupChat models (technically optional)
    user = db.relationship('User', lazy=True, overlaps="group_chats,members")
    group = db.relationship('GroupChat', lazy=True, overlaps="group_chats,members")
    
    def __repr__(self):
        return f"GroupMembership(user_id={self.user_id}, group_id={self.group_id})"

class GroupChat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    #relationship to the user who created this group
    creator = db.relationship('User', backref='created_group_chats', lazy=True)
    
    #relationships to messages within this group chat
    messages = db.relationship('Message', backref='group_chat_obj', lazy='dynamic', cascade='all, delete-orphan')
    
    #relationship to members of this group chat (many-to-many via GroupMembership)
    members = db.relationship(
        'User',
        secondary='group_membership', # The name of the association table
        primaryjoin=id == GroupMembership.group_id, # <--- Use GroupMembership.group_id directly
        secondaryjoin=GroupMembership.user_id == User.id, # <--- Use GroupMembership.user_id and User.id directly
        back_populates='group_chats',
        lazy='dynamic'
    )
    
    def __repr__(self):
        return f"GroupChat('{self.name}', id={self.id})"

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    group_chat_id = db.Column(db.Integer, db.ForeignKey('group_chat.id'), nullable=True)
    content = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, index=False, default=datetime.utcnow)
    is_read = db.Column(db.Boolean, default=False)
    
    #relationships to access sender and receiver User object
    sender = db.relationship('User', foreign_keys=[sender_id], backref='sent_messages')
    receiver = db.relationship(
        'User', 
        foreign_keys=[receiver_id], 
        backref='received_messages', 
        primaryjoin=db.and_(
            receiver_id == User.id, 
            group_chat_id.is_(None)
        )
    )
    
    #validation: a message must be either a direct message or a group message
    __table_args__ = (
        # Place your CheckConstraint here directly
        CheckConstraint(
            '(receiver_id IS NOT NULL AND group_chat_id IS NULL) OR (receiver_id IS NULL AND group_chat_id IS NOT NULL)',
            name='receiver_xor_group'
        ),
        # If you had any other table arguments (like UniqueConstraint), they would go here too
    )
 
    def __repr__(self):
        if self.receiver_id:
            return f"DM(id='{self.id}', from='{self.sender_id}', to='{self.receiver_id}', timestamp='{self.timestamp}')"
        elif self.group_chat_id:
            return f"GroupMsg(id='{self.id}', from='{self.sender_id}', group='{self.group_chat_id}', timestamp='{self.timestamp}')"
        else:
            return f"Message(id='{self.id}', type='INVALID', timestamp='{self.timestamp}')"

class Story(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False) #creator of the story
    media_file = db.Column(db.String(255), nullable=False)
    caption = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime, index=True, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, default=lambda: datetime.utcnow() + timedelta(hours=24)) #expiration 
    
    #relationship to the User who created the story
    author = db.relationship('User', backref=db.backref('stories', lazy='dynamic'))
    
    def __repr__(self):
        return f"Story(id={self.id}, user_id={self.user_id}, media_file='{self.media_file}', expires_at='{self.expires_at}')"

class StoryView(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    story_id = db.Column(db.Integer, db.ForeignKey('story.id'), nullable=False)
    viewed_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id', 'story_id', name='_user_story_uc'),)

    # viewer relationship points to User, and creates 'story_views' on User
    viewer = db.relationship('User', backref=db.backref('story_views', lazy='dynamic')) 
    # story relationship points to Story, and creates 'views' on Story
    story = db.relationship('Story', backref=db.backref('views', lazy='subquery', cascade='all, delete-orphan'))

    def __repr__(self):
        return f"StoryView(user_id={self.user_id}, story_id={self.story_id}, viewed_at='{self.viewed_at}')"

class SavedPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    # This ensures a user can only save a specific post once
    __table_args__ = (db.UniqueConstraint('user_id', 'post_id', name='_user_post_uc'),)

    # Relationships to easily access the user who saved it and the post itself
    user = db.relationship('User', backref=db.backref('saved_posts_collection', lazy='dynamic')) # 'saved_posts_collection' to avoid conflict with 'saved_posts' route
    post = db.relationship('Post', backref=db.backref('savers', lazy='dynamic')) # 'savers' for users who saved this post

    def __repr__(self):
        return f"SavedPost(user_id={self.user_id}, post_id={self.post_id})"

class Block(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    blocker_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    blocked_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    # This ensures a user can only block another specific user once
    __table_args__ = (db.UniqueConstraint('blocker_id', 'blocked_id', name='_user_block_uc'),)

    # Relationships
    # 'blocker' refers to the user who initiated the block
    blocker = db.relationship('User', foreign_keys=[blocker_id], backref=db.backref('blocking_users', lazy='subquery'))
    # 'blocked_user' refers to the user who is being blocked
    blocked_user = db.relationship('User', foreign_keys=[blocked_id], backref=db.backref('blocked_by_users', lazy='subquery'))

    def __repr__(self):
        return f"Block(blocker={self.blocker_id}, blocked={self.blocked_id})"

class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, unique=True)
    stripe_subscription_id = db.Column(db.String(100), unique=True, nullable=False)
    stripe_price_id = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), nullable=False, default='active')
    
    # CRITICAL FIX: Make current_period_end nullable
    current_period_end = db.Column(db.DateTime, nullable=True) # <--- True
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', backref=db.backref('subscription', uselist=False))

    def __repr__(self):
        return f"Subscription(user_id={self.user_id}, status='{self.status}')"

def get_dashboard_story_reel_data(current_user):
    if not current_user:
        return []

    now = datetime.utcnow()
    
    reel_data_dict = {}

    # --- 1. ALWAYS ADD THE CURRENT USER'S DATA FIRST ---
    # Fetch all active stories for the current user (as a list)
    current_user_active_stories_list = Story.query.filter(
        Story.user_id == current_user.id,
        Story.expires_at > now
    ).all() # Use .all() to get the list of stories
    
    current_user_has_active_stories = len(current_user_active_stories_list) > 0 
    
    # CRITICAL DEBUG: Print the value of current_user_has_active_stories
    print(f"DEBUG (Reel Data): For {current_user.username}: current_user_has_active_stories = {current_user_has_active_stories}")

    has_unviewed_for_current_user = False
    if current_user_has_active_stories:
        my_own_story_views = {sv.story_id for sv in current_user.story_views if sv.story.user_id == current_user.id}
        
        all_my_active_stories_viewed_by_me = True
        for story in current_user_active_stories_list:
            if story.id not in my_own_story_views:
                all_my_active_stories_viewed_by_me = False
                break
        
        has_unviewed_for_current_user = not all_my_active_stories_viewed_by_me

    reel_data_dict[current_user.id] = {
        'user_obj': current_user,
        'has_active_stories': current_user_has_active_stories,
        'has_unviewed': has_unviewed_for_current_user
    }

    # --- 2. Add data for followed users (excluding current user) who have active stories ---
    # Fetch followed user IDs, ensuring lazy='subquery' or similar for 'following'
    followed_user_ids = [followed.id for followed in current_user.following if followed.id != current_user.id]

    if followed_user_ids: # Only query if there are followed users (excluding self)
        active_stories_from_followed = Story.query.options(
            joinedload(Story.author),
            joinedload(Story.views) # Eager load views to check 'has_unviewed'
        ).filter(
            Story.user_id.in_(followed_user_ids),
            Story.expires_at > now
        ).order_by(Story.timestamp.desc()).all()

        for story in active_stories_from_followed:
            user_id = story.user_id
            if user_id not in reel_data_dict: # Add if not already processed (e.g., not current_user)
                reel_data_dict[user_id] = {
                    'user_obj': story.author,
                    'has_active_stories': True,
                    'has_unviewed': False # Default, will be updated
                }
            
            # Check if current_user has viewed *this specific story*
            # For simplicity, if ANY story from this user is unviewed, set the flag
            if current_user:
                view_exists = False
                for view in story.views:
                    if view.user_id == current_user.id:
                        view_exists = True
                        break
                if not view_exists:
                    reel_data_dict[user_id]['has_unviewed'] = True


    # --- 3. Convert dictionary to a list and sort for display ---
    sorted_reel_data = list(reel_data_dict.values())
    
    # Custom sort: Current user first, then others (unviewed first, then alphabetical)
    sorted_reel_data.sort(key=lambda x: (
        x['user_obj'].id != current_user.id, # False for current_user (comes first), True for others
        not x['has_unviewed'],               # False for unviewed (comes before True/viewed)
        x['user_obj'].username.lower()       # Alphabetical for ties
    ))

    print(f"DEBUG (Reel Data): Final sorted_reel_data for {current_user.username}:")
    for data in sorted_reel_data:
        print(f"  - User: {data['user_obj'].username}, Active: {data['has_active_stories']}, Unviewed: {data['has_unviewed']}")

    return sorted_reel_data

def get_blocked_user_ids(current_user):
    """
    Returns a tuple of (users_blocked_by_me_ids, users_who_blocked_me_ids).
    Assumes User.blocking_users and User.blocked_by_users are lazy='subquery'.
    """
    if not current_user:
        print("DEBUG (Blocking): No current_user, returning empty blocked sets.")
        return set(), set()

    # Get IDs of users current_user has blocked
    # current_user.blocking_users is an InstrumentedList (due to lazy='subquery')
    blocked_by_me_ids = {block_rel.blocked_id for block_rel in current_user.blocking_users}

    # Get IDs of users who have blocked current_user
    # current_user.blocked_by_users is an InstrumentedList (due to lazy='subquery')
    blocked_me_ids = {block_rel.blocker_id for block_rel in current_user.blocked_by_users}
    
    print(f"DEBUG (Blocking): current_user.id: {current_user.id}")
    print(f"DEBUG (Blocking): Users blocked by {current_user.username}: {blocked_by_me_ids}")
    print(f"DEBUG (Blocking): Users who blocked {current_user.username}: {blocked_me_ids}")
    
    return blocked_by_me_ids, blocked_me_ids

def apply_blocking_filters_to_query(query, current_user):
    if not current_user:
        print("DEBUG (Filter): No current_user, skipping blocking filters.")
        return query

    blocked_by_me_ids, blocked_me_ids = get_blocked_user_ids(current_user)
    all_blocked_related_ids = blocked_by_me_ids.union(blocked_me_ids)

    if not all_blocked_related_ids:
        print("DEBUG (Filter): No blocked users, skipping blocking filters.")
        return query

    # --- CRITICAL FIX: Direct Model Class Determination ---
    model_class = None
    if query.column_descriptions and query.column_descriptions[0]:
        # This is the most direct way for queries selecting mapped classes
        # column_descriptions[0]['entity'] or ['expr'] will directly be the class (e.g., <class 'app.Post'>)
        if 'entity' in query.column_descriptions[0] and query.column_descriptions[0]['entity']:
            model_class = query.column_descriptions[0]['entity']
        elif 'expr' in query.column_descriptions[0] and query.column_descriptions[0]['expr']:
            model_class = query.column_descriptions[0]['expr']

    if not model_class:
        print(f"DEBUG: STILL FAILED to determine model_class for query: {query}")
        print(f"DEBUG: Column descriptions: {query.column_descriptions}")
        return query # Return original query if we can't filter

    if model_class == Post:
        query = query.filter(not_(Post.user_id.in_(all_blocked_related_ids)))
        print(f"DEBUG: Filtering Post query by blocked_ids: {all_blocked_related_ids}") # Add debug
    elif model_class == User:
        query = query.filter(not_(User.id.in_(all_blocked_related_ids)))
        print(f"DEBUG: Filtering User query by blocked_ids: {all_blocked_related_ids}") # Add debug
    else:
        print(f"DEBUG: No blocking filter applied for model_class: {model_class}") # Add debug

    return query

@app.before_request
def load_logged_in_user(): # Your function name
    user_id = session.get('user_id')
    if user_id is None:
        g.user = None
    else:
        # Use first() to get the user from the database
        g.user = db.session.query(User).options(
            joinedload(User.blocking_users),
            joinedload(User.blocked_by_users),
            joinedload(User.subscription)
        ).filter(User.id == user_id).first()
#---MODIFIED HOME ROUTE---
@app.route('/')    
def home():
    return redirect(url_for('register')) #key change

@app.route('/register', methods=['GET', 'POST']) #define a root to allow GET and POST requests
def register():
    '''This function will be executed when a user visits the root URL.'''
    if request.method == 'POST':
        #runs when form is submitted (POST request)
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
    
        #---BASIC VALIDATION---
        if not username or not email or not password or not confirm_password:
            flash('All fields are required!', 'danger') #danger is a category for styling
            return redirect(url_for('register')) #redirect back to registration page
        
        if password != confirm_password:
            flash('Passwords do not match!', 'danger')
            return redirect(url_for('register'))
        
        #check if username or email already exists
        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            flash('Username already exists. Please choose a different one.', 'danger')
            return redirect(url_for('register'))
        
        existing_email = User.query.filter_by(email=email).first()
        if existing_email:
            flash('Email already registered. Please use a different email.', 'danger')
            return redirect(url_for('register'))
        
        #generate a hash of the password before storing it
        hashed_password = generate_password_hash(password)
        
        #create new user object
        new_user = User(username=username, email=email, password_hash=hashed_password)
        
        #add to database and commit
        try:
            db.session.add(new_user)
            db.session.commit()
            flash('Your account has been created successfully! You can now log in.', 'success')
            return redirect(url_for('home')) #redirect to home page after successful registration
        except Exception as e:
            db.session.rollback() #incase of error
            flash(f'an error occurred during registration. {e}', 'danger')
            return redirect(url_for('register'))
        
    #this block runs when user first visits the page (GET request)
    return render_template('register.html')
    
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email_or_username = request.form.get('email_or_username')
        password = request.form.get('password')
        
        if not email_or_username or not password:
            flash('Please enter both email/usernmae and password', 'danger')
            return redirect(url_for('login'))
        
        #try to find user by username or email
        user = User.query.filter_by(username=email_or_username).first()
        if not user: #if not found by username, try email
            user = User.query.filter_by(email=email_or_username).first()
            
        if user and check_password_hash(user.password_hash, password):
            #password is correct. log user in
            session['user_id'] = user.id
            flash(f'Welcome back, {user.username}!', 'success')
            return redirect(url_for('dashboard')) #redirect to a new dashboard page
        else:
            flash('Login Unsuccessful. Please check username/email and password.', 'danger')
            return redirect(url_for('login'))   
        
    return render_template('login.html')     

@app.route('/logout', methods=['GET', 'POST'])
def logout():
    session.pop('user_id', None) #remove user_id from session
    flash('You have been logged out', 'info')
    return redirect(url_for('home'))

@app.route('/dashboard')
# REMOVED: @login_required (as per your preference for manual check)
def dashboard():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view your dashboard.', 'danger')
        return redirect(url_for('login'))

    # Fetch all posts from the database from newest to oldest
    # Apply eager loading for author, likes, and comments
    all_posts_query = Post.query.options(
        joinedload(Post.author),
        joinedload(Post.likes),
        joinedload(Post.comments).joinedload(Comment.author) # Ensure Comment is imported
    ).order_by(Post.date_posted.desc())

    # CRITICAL: Apply blocking filters to the posts query
    all_posts = apply_blocking_filters_to_query(all_posts_query, g.user).all() # Apply filter here
    
    # helper function to get story reel data
    # NOTE: The story reel data fetch below is redundant if get_dashboard_story_reel_data is used.
    # It seems you have duplicated logic for story_reel_data.
    # You should only call get_dashboard_story_reel_data once.
    story_reel_data = get_dashboard_story_reel_data(g.user)
    
    # The block below (fetch stories for dashboard reel... to stories_by_user = sorted(...))
    # is a duplicate of the logic inside get_dashboard_story_reel_data.
    # You should remove this duplicate block.
    
    # REMOVE START of DUPLICATE STORY REEL LOGIC
    # now = datetime.utcnow()
    # followed_user_ids = [followed.id for followed in g.user.following.all()]
    # followed_user_ids.append(g.user.id)
    # active_stories = Story.query.options(joinedload(Story.author)).filter(
    #     Story.user_id.in_(followed_user_ids),
    #     Story.expires_at > now
    # ).order_by(Story.timestamp.desc()).all()
    # stories_by_user = {}
    # viewed_story_ids = {sv.story_id for sv in g.user.story_views.all()}
    # for story in active_stories:
    #     user_id = story.user_id
    #     if user_id not in stories_by_user:
    #         stories_by_user[user_id] = {
    #             'user_obj': story.author,
    #             'stories': [],
    #             'has_unviewed': False
    #         }
    #     stories_by_user[user_id]['stories'].append(story)
    #     if story.id not in viewed_story_ids:
    #         stories_by_user[user_id]['has_unviewed'] = True 
    # story_reel_data = sorted(
    #     stories_by_user.values(),
    #     key=lambda x: (x['user_obj'].id != g.user.id,
    #                    not x['has_unviewed'],
    #                    x['user_obj'].username.lower()
    #                    )
    # )
    # REMOVE END of DUPLICATE STORY REEL LOGIC
    
    return render_template('dashboard.html',
                           posts=all_posts,
                           Comment=Comment, # Ensure Comment is passed if used in template
                           story_reel_data=story_reel_data # This is the correct one from the helper function
                           )
    
@app.route('/create_post', methods=['GET', 'POST'])
def create_post():
    if 'user_id' not in session:
        flash('Please log in to create a post.', 'danger')
        return redirect(url_for('login'))

    if request.method == 'POST':
        title = request.form.get('title')
        content = request.form.get('content')
        user_id = g.user.id

        if not title or not content:
            flash('Both title and content are required!', 'danger')
            return redirect(url_for('create_post'))
        
        # Create the new Post object first
        new_post = Post(title=title, content=content, user_id=user_id)
        db.session.add(new_post)
        
        try:
            # Handle multiple media file uploads
            media_files = request.files.getlist('media_file')

            for media_file_obj in media_files:
                if media_file_obj and media_file_obj.filename != '':
                    if allowed_file(media_file_obj.filename):
                        filename = secure_filename(media_file_obj.filename)
                        file_extension = filename.rsplit('.', 1)[1].lower()
                        file_type = 'video' if file_extension in ['mp4', 'mov', 'avi'] else 'image'
                        
                        # Generate a unique filename
                        unique_filename = f"{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}.{file_extension}"
                        filepath = os.path.join(app.config['POST_MEDIA_FOLDER'], unique_filename)
                        
                        # Save the file to the server
                        media_file_obj.save(filepath)

                        # Create a new PostMedia object and link it to the post
                        new_media = PostMedia(filename=unique_filename, file_type=file_type, post=new_post)
                        db.session.add(new_media)
                    else:
                        flash(f'Invalid file type for media upload: {media_file_obj.filename}', 'danger')
                        # You may want to delete the post if an invalid file is found
                        db.session.rollback()
                        return redirect(url_for('create_post'))

            db.session.commit()
            flash('Your post has been published!', 'success')
            return redirect(url_for('dashboard'))

        except Exception as e:
            db.session.rollback()
            flash(f'An error occurred while publishing your post: {e}', 'danger')
            return redirect(url_for('create_post'))

    return render_template('create_post.html')

@app.route('/my_account')
def my_account():
    #ensure user logged in 
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view your account', 'danger')
        return redirect(url_for('login'))
    

    #fetch only current user's posts
    user_posts = Post.query.filter_by(user_id=g.user.id).order_by(Post.date_posted.desc()).all()
    
    # --- CRITICAL FIX: Access the relationship attributes on g.user ---
    all_followers = list(g.user.followers) # Access the backref 'followers' on g.user
    all_following = list(g.user.following) # Access the 'following' relationship on g.user

    # Sort and limit them in Python (this part remains correct)
    followers_users = sorted(all_followers, key=lambda u: u.username.lower())[:50]
    following_users = sorted(all_following, key=lambda u: u.username.lower())[:50]

    # Calculate follow counts (len() is correct here, and refers to relationship attributes)
    follower_count = len(g.user.followers)
    following_count = len(g.user.following)
    
    has_unviewed_my_stories = False
    has_active_my_stories = False
    
    if g.user:
        now = datetime.utcnow()
        active_my_stories = Story.query.filter(
            Story.user_id == g.user.id,
            Story.expires_at > now 
        ).all()

        print(f"DEBUG (My Account): User: {g.user.username} (ID: {g.user.id})")
        print(f"DEBUG (My Account): Active Stories for myself: {[s.id for s in active_my_stories]}")

        if active_my_stories:
            has_active_my_stories = True
            #get IDs of stories the current user has viewed
            my_viewed_story_ids = {sv.story_id for sv in g.user.story_views.all()}
            print(f"DEBUG (My Account): My Viewed Story IDs: {my_viewed_story_ids}")

            
            for story in active_my_stories:
                if story.id not in my_viewed_story_ids:
                    has_unviewed_my_stories = True
                    print(f"DEBUG (My Account): Found unviewed story ID: {story.id} for myself.")
                    break
                
        print(f"DEBUG (My Account): Final has_unviewed_my_stories: {has_unviewed_my_stories}")
        print(f"DEBUG (My Account): Final has_active_my_stories: {has_active_my_stories}")
        
    
    print(f"DEBUG (My Account): g.user.is_verified = {g.user.is_verified}")
    if hasattr(g.user, 'subscription') and g.user.subscription: # Check if subscription relationship exists and is loaded
        print(f"DEBUG (My Account): g.user.subscription status = {g.user.subscription.status}")
        print(f"DEBUG (My Account): g.user.subscription period_end = {g.user.subscription.current_period_end}")
    else:
        print("DEBUG (My Account): No subscription object on g.user.")

    
    return render_template('my_account.html',
                           user=g.user,
                           posts=user_posts,
                           Comment=Comment,
                           follower_count=follower_count,
                           following_count=following_count,
                           followers_users=followers_users,
                           following_users=following_users,
                           has_unviewed_my_stories=has_unviewed_my_stories,
                           has_unviewed_stories=has_unviewed_my_stories,
                           has_active_stories=has_active_my_stories
                          )

@app.route('/edit_profile', methods=['GET', 'POST'])
def edit_profile():
    # Ensure user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to edit your account', 'danger')
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        # Get the biography from the form
        g.user.biography = request.form.get('biography')
        
        # Handle profile picture upload and cropping
        if 'profile_picture' in request.files:
            profile_picture_file = request.files['profile_picture']
            
            if profile_picture_file.filename != '':  # Check if a file was selected
                try:
                    # Get the crop data from the hidden input field
                    crop_data_json = request.form.get('crop_data')
                    if crop_data_json:
                        crop_data = json.loads(crop_data_json)
                    else:
                        crop_data = None
                    
                    # Open the image file with Pillow
                    img = Image.open(profile_picture_file)

                    # Ensure image is in RGB mode for consistency
                    if img.mode not in ('RGB', 'RGBA'):
                        img = img.convert('RGB')

                    # Apply cropping if crop data is available
                    if crop_data:
                        left = int(crop_data['x'])
                        top = int(crop_data['y'])
                        right = int(crop_data['x'] + crop_data['width'])
                        bottom = int(crop_data['y'] + crop_data['height'])
                        
                        # Crop the image using the coordinates
                        img = img.crop((left, top, right, bottom))
                        
                    # Resize the image to a standard size for profile pictures
                    # Use a consistent size like 200x200
                    img.thumbnail((200, 200), Image.Resampling.LANCZOS)
                    
                    # Generate a secure filename and save the processed image
                    filename = secure_filename(profile_picture_file.filename)
                    filepath = os.path.join(app.config['PROFILE_PICS_FOLDER'], filename)
                    img.save(filepath)
                    
                    # Update the user object with the new filename
                    g.user.profile_picture = filename
                    
                except Exception as e:
                    flash(f'An error occurred during image processing: {e}', 'danger')
                    db.session.rollback() # Rollback any changes
                    return redirect(url_for('edit_profile'))
        
        try:
            db.session.commit()  # Save all changes to the database
            flash('Your profile has been updated!', 'success')
            return redirect(url_for('my_account'))
        except Exception as e:
            db.session.rollback()
            flash(f'An error occurred while updating your profile: {e}', 'danger')
            return redirect(url_for('edit_profile'))
        
    return render_template('edit_profile.html', user=g.user) 

#edit psot route
@app.route('/post/<int:post_id>/edit', methods=['GET', 'POST'])
def edit_post(post_id):
    # 1. Ensure user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to edit posts.', 'danger')
        return redirect(url_for('login'))

    # 2. Fetch the post
    post = Post.query.get_or_404(post_id) # get_or_404 raises 404 if post not found

    # 3. Check if the logged-in user is the author of the post (Authorization)
    if post.user_id != g.user.id:
        flash('You are not authorized to edit this post.', 'danger')
        return redirect(url_for('my_account')) # Redirect to their own account if not authorized

    if request.method == 'POST':
        # Get updated data from the form
        title = request.form.get('title')
        content = request.form.get('content')

        if not title or not content:
            flash('Both title and content are required!', 'danger')
            return redirect(url_for('edit_post', post_id=post.id)) # Redirect back to edit page

        # Update the post object
        post.title = title
        post.content = content

        try:
            db.session.commit() # Save changes to the database
            flash('Your post has been updated!', 'success')
            return redirect(url_for('my_account')) # Redirect back to "My Account" page
        except Exception as e:
            db.session.rollback()
            flash(f'An error occurred while updating your post: {e}', 'danger')
            return redirect(url_for('edit_post', post_id=post.id))

    # For GET requests, render the form with existing post data
    return render_template('edit_post.html', post=post)

#delete post route
@app.route('/post/<int:post_id>/delete', methods=['POST'])
def delete_post(post_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to delete posts', 'danger')
        return redirect(url_for('login'))
    
    post = Post.query.get_or_404(post_id)
    
    if post.user_id != g.user.id:
        flash('You are not authorized to delete this post.', 'danger')
        return redirect(url_for('my_account'))
    
    try:
        db.session.delete(post)
        db.session.commit()
        flash('Your post has been deleted!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'An error occurred while deleting your post: {e}', 'danger') 
        
    return redirect(url_for('my_account'))     

#follow user route
@app.route('/follow/<username>', methods=['POST'])
def follow(username):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to follow users.', 'danger')
        return redirect(url_for('login'))
    
    #find the user to follow
    user_to_follow = User.query.filter_by(username=username).first()
    
    #check if user to follow exists
    if user_to_follow is None:
        flash(f'User "{username}" not found', 'danger')
        return redirect(url_for('dashboard'))
    
    #prevent user from following themselves
    if user_to_follow.id == g.user.id:
        flash('You cannot follow yourself!', 'warning')
        return redirect(url_for('user_profile', username=username))
    
    #preform follow action
    g.user.follow(user_to_follow)
    try:
        db.session.commit()
        flash(f'You are now following {user_to_follow.username}!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error following user: {e}', 'danger')
        
    return redirect(url_for('user_profile', username=username)) #redirect back to profile       
        
#unfollow user route
@app.route('/unfollow/<username>', methods=['POST'])
def unfollow(username):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to unfollow users', 'danger')
        return redirect(url_for('login'))
    
    #find the user to unfollow
    user_to_unfollow = User.query.filter_by(username=username).first()
    
    #check if user to unfollow exists
    if user_to_unfollow is None:
        flash(f'User "{username}" not found.', 'danger')
        return redirect(url_for('dashboard'))
    
    #prevent user from unfollowing themselves (shouldn't happen bu good to check)
    if user_to_unfollow.id == g.user.id:
        flash('You cannot unfollow yourself', 'warning')
        return redirect(url_for('user_profile', username=username))
        
    #unfollow action
    g.user.unfollow(user_to_unfollow)
    try:
        db.session.commit()
        flash(f'You have unfollowed {user_to_unfollow.username}.', 'info')
    except Exception as e:
        db.session.rollback()
        flash(f'Error unfollowing user: {e}', 'danger')
        
    return redirect(url_for('user_profile', username=username))        
        
@app.route('/search', methods=['GET', 'POST']) # Your existing methods
def search():
    # authentication check
    if 'user_id' not in session or g.user is None:
        flash('Please log in to search for users.', 'danger')
        return redirect(url_for('login'))
    
    search_query = request.args.get('query', '').strip() # Renamed 'query' to 'search_query' for clarity
    users = [] # Renamed 'users' to 'search_results' for clarity, consistent with template
    
    if search_query:
        # Perform a case-insensitive search on the username
        base_search_query = User.query.filter(User.username.ilike(f'%{search_query}%'))
        
        # CRITICAL: Apply blocking filters to search results
        # This will filter out users that the current user has blocked or who have blocked the current user
        users = apply_blocking_filters_to_query(base_search_query, g.user).all()
        
    return render_template('search.html', users=users, query=search_query) # Pass 'users' and 'query'        
        
@app.route('/profile/<username>') # This is the main route for viewing any profile
@app.route('/user_profile')      # You might have had this for viewing 'my' profile (optional)
def user_profile(username=None): # Make username optional for the /user_profile route
    # Authentication check
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view profiles.', 'danger')
        return redirect(url_for('login'))

    current_user = g.user # Get the logged-in user

    # Determine which user's profile to display
    if username is None:
        # If no username is provided in the URL (e.g., accessed via /user_profile)
        # Display the logged-in user's profile
        user_to_display = current_user # Use current_user directly
    else:
        # If a username is provided in the URL (e.g., /profile/john_doe)
        user_to_display = User.query.filter_by(username=username).first_or_404()

    # CRITICAL: Check if current_user is blocked by profile_user, or vice-versa, redirect
    if current_user.is_blocking(user_to_display) or user_to_display.is_blocking(current_user):
        flash(f'You cannot view the profile of {user_to_display.username} due to blocking settings.', 'danger')
        return redirect(url_for('dashboard')) # Redirect if interaction is blocked

    # Fetch posts by user_to_display
    posts_query = Post.query.options(
        joinedload(Post.author),
        joinedload(Post.likes),
        joinedload(Post.comments).joinedload(Comment.author) # Ensure Comment is imported
    ).filter_by(user_id=user_to_display.id).order_by(Post.date_posted.desc())

    # CRITICAL: Apply blocking filters to the posts query
    posts = apply_blocking_filters_to_query(posts_query, current_user).all() # Apply filter here
    
    # Determine if g.user is following this profile user_to_display
    is_following = False
    if current_user and user_to_display.id != current_user.id: # Use current_user
        is_following = current_user.is_following(user_to_display)

    # Get follower and following counts
    # Ensure User.followers and User.following are lazy='subquery' for len() and iteration
    follower_count = len(user_to_display.followers) # Use len() instead of .count()
    following_count = len(user_to_display.following) # Use len() instead of .count()

    has_unviewed_profile_stories = False
    has_active_profile_stories = False
    
    if current_user: # Use current_user
        now = datetime.utcnow()
        #get all active stories by the profile user
        active_profile_stories = Story.query.options(
            joinedload(Story.views) # Eager load views to check unviewed status
        ).filter(
            Story.user_id == user_to_display.id,
            Story.expires_at > now 
        ).all()
        
        print(f"DEBUG (Profile): Viewing {user_to_display.username} (ID: {user_to_display.id})")
        print(f"DEBUG (Profile): Active Stories for {user_to_display.username}: {[s.id for s in active_profile_stories]}")
        
        if active_profile_stories:
            has_active_profile_stories = True
            #if viewing your own profile, your stories are considered viewed by you
            if current_user.id == user_to_display.id:
                has_unviewed_profile_stories = False # Your own stories are never unviewed by you
            else: #if viewing someone else's profile, check if their stories are unviewed by current_user        
                # Ensure User.story_views is lazy='subquery' for direct iteration
                viewed_story_ids_by_current_user = {sv.story_id for sv in current_user.story_views}
                print(f"DEBUG (Profile - Other): My Viewed Story IDs (current_user): {viewed_story_ids_by_current_user}")
                for story in active_profile_stories:
                    if story.id not in viewed_story_ids_by_current_user:
                        has_unviewed_profile_stories = True
                        print(f"DEBUG (Profile - Other): Found unviewed story ID: {story.id} for {user_to_display.username}")
                        break #found at least one unviewed, no need to check further

        print(f"DEBUG (Profile): Final has_unviewed_profile_stories: {has_unviewed_profile_stories}")
        print(f"DEBUG (Profile): Final has_active_profile_stories: {has_active_profile_stories}")

    # Render your existing user_profile.html template
    return render_template('user_profile.html',
                           profile_user=user_to_display, # Pass the user object to the template
                           posts=posts,
                           is_following=is_following,
                           follower_count=follower_count,
                           following_count=following_count,
                           has_unviewed_stories=has_unviewed_profile_stories,
                           has_active_stories=has_active_profile_stories,
                           Comment=Comment)      
        
@app.route('/like/<int:post_id>', methods=['POST'])
def like_post(post_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to like posts', 'danger')
        return redirect(url_for('login'))
    
    post = Post.query.get_or_404(post_id) #get post or return404
    
    #check if user already liked post
    if g.user.has_liked(post):
        flash('You have already liked this post', 'info')
    else:
        #create new like entry and add it to db
        like = Like(user_id=g.user.id, post_id=post.id)
        db.session.add(like)
        try:
            db.session.commit()
            flash('Post liked!', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error liking post: {e}', 'danger')
            
    return redirect(request.referrer or url_for('dashboard'))

@app.route('/unlike/<int:post_id>', methods=['POST'])
def unlike_post(post_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to unlike posts', 'danger')
        return redirect(url_for('login'))
    
    post = Post.query.get_or_404(post_id)
    
    #find specific like entry by this user for this post
    like = Like.query.filter_by(user_id=g.user.id, post_id=post.id).first()
    
    if like:
        db.session.delete(like)
        try:
            db.session.commit()
            flash('Post unliked', 'info')
        except Exception as e:
            db.session.rollback()
            flash(f'Error unliking post {e}', 'danger')
    else:
        flash('You have not liked this post.', 'info')
        
    return redirect(request.referrer or url_for('dashbaord'))                
        
def get_user_likes_matrix():
    '''fetches all user-post likes from the database and
    returns them in a dictionary suitable for similarity calculations.
    
    Returns:
        dict: a dictionary where keys are user IDs and values are sets
        of post IDs they liked. eg. {101, 105, 110}
    '''
    user_likes = defaultdict(set)
    #fetch all Like entries. We need user_id and post_id
    all_likes = db.session.query(Like.user_id, Like.post_id).all()
    
    for user_id, post_id, in all_likes:
        user_likes[user_id].add(post_id)
        
    return user_likes

def calculate_jaccard_similarity(set1, set2):  
    #calculates jaccard similarity between two sets
    intersection = len(set1.intersection(set2)) 
    union = len(set1.union(set2))
    if union == 0: #avoid div by 0 if both sets are empty
        return 0.0
    return intersection / union

def get_recommendations(current_user_id, num_recommendations=10, num_similar_user=5):
    '''generates post recommendations for a given user based on liked posts
    of similar users (using jaccard similarity)
    '''
    print(f"DEBUG (Recommendations): Starting for user_id: {current_user_id}")
    user_likes_data = get_user_likes_matrix()
    
    # Use g.user to pass to get_blocked_user_ids/apply_blocking_filters_to_query
    current_user_obj = g.user 

    if current_user_id not in user_likes_data or not user_likes_data[current_user_id]:
        print("DEBUG (Recommendations): User has no likes or doesn't exist, falling back to popular posts.")
        return get_popular_posts(num_recommendations, current_user_obj=current_user_obj) # CRITICAL FIX: Pass current_user_obj
    
    current_user_liked_posts = user_likes_data[current_user_id]
    print(f"DEBUG (Recommendations): Current user liked posts: {current_user_liked_posts}")
    
    # 1. find similar users
    similarities = []
    for user_id, liked_posts in user_likes_data.items():
        if user_id == current_user_id:
            continue
        
        # we only care about the users who have at least liked one post the current user also liked
        # or users who have liked posts that might be relevant
        if not liked_posts.isdisjoint(current_user_liked_posts):
            similarity = calculate_jaccard_similarity(current_user_liked_posts, liked_posts) 
            similarities.append((user_id, similarity))
            
    # sort by similarity in descending order
    similarities.sort(key=lambda x: x[1], reverse=True)
        
    # select top N similar users
    top_similar_users = similarities[:num_similar_user]
    
    print(f"DEBUG (Recommendations): Top similar users: {top_similar_users}")
        
    # 2. collect recommendations from similar users
    recommended_post_ids = set()
    for similar_user_id, _ in top_similar_users:
        for post_id in user_likes_data[similar_user_id]:
            # only recommend posts the current user hasn't liked yet
            if post_id not in current_user_liked_posts:
                recommended_post_ids.add(post_id)
                print(f"DEBUG (Recommendations): Raw recommended_post_ids (before final filter): {recommended_post_ids}")
                                
    # Fetch the actual Post objects with eager loading
    recommended_posts_query = Post.query.options(
        joinedload(Post.comments).joinedload(Comment.author),
        joinedload(Post.likes)
    ).filter(Post.id.in_(recommended_post_ids))

    # CRITICAL: Apply blocking filters to the recommended posts query
    recommended_posts = apply_blocking_filters_to_query(recommended_posts_query, current_user_obj).all() # Pass g.user here
                            
    print(f"DEBUG (Recommendations): Final recommended_posts count (after blocking filter): {len(recommended_posts)}")
    print(f"DEBUG (Recommendations): Final recommended_posts IDs: {[p.id for p in recommended_posts]}")                        
                                
    # optional: sort recommendations (data posted or some type of score)
    recommended_posts.sort(key=lambda p: p.date_posted, reverse=True)
    
    # return only the desired number of recommendations
    return recommended_posts[:num_recommendations]                 
        
def get_popular_posts(num_posts=10, time_window_days=7, current_user_obj=None):
    '''fetches popular posts (most liked in the last N days)
    This serves as a fallback recommendation strategy.
    '''
    print(f"DEBUG (Popular Posts): Starting for user_obj: {current_user_obj.username if current_user_obj else 'None'}")
    # calculate cutoff date
    cutoff_date = datetime.utcnow() - timedelta(days=time_window_days)
    
    # Define the aggregated like_count expression
    like_count_expression = db.func.count(Like.id).label('like_count') 

     # --- Step 1: Create a base query for Posts, applying blocking filters ---
    # This query will select *only the ID* from posts that are not blocked.
    # We need this explicit selection to ensure the 'id' is a direct column.
    filtered_post_ids_query = db.session.query(Post.id).options(joinedload(Post.author)).order_by(Post.date_posted.desc()) # Start with eager loading for author
    if current_user_obj:
        # Apply blocking filters, specifically filtering the Post model
        filtered_post_ids_query = apply_blocking_filters_to_query(filtered_post_ids_query, current_user_obj)

    # Make it a CTE to use for joining and ensuring distinct IDs
    filtered_post_ids_cte = filtered_post_ids_query.cte('filtered_post_ids_cte')

    print(f"DEBUG (Popular Posts): filtered_post_ids_cte query generated.")

    # --- Step 2: Build the popular_posts_cte for popularity calculation ---
    # Now, we join Like directly to the Post table, and filter based on our CTE's IDs.
    popular_posts_cte = db.session.query(
        Post.id.label('post_id'), # Select post ID from the original Post table
        like_count_expression
    ).join(
        Like, Post.id == Like.post_id # Join Like directly to Post
    ).filter(
        Like.timestamp >= cutoff_date, # Filter likes by timestamp
        Post.id.in_(db.session.query(filtered_post_ids_cte.c.id)) # CRITICAL FIX: Filter posts by IDs from the filtered_post_ids_cte
    ).group_by(Post.id).cte('popular_posts_cte') # Use Post.id for grouping, name the CTE
    print(f"DEBUG (Popular Posts): popular_posts_cte query generated.")

    # --- Step 3: Query the final Post objects, joining with the popularity CTE ---
    # Eager load all required relationships (author, comments, likes)
    popular_posts = Post.query.options(
        joinedload(Post.author),
        joinedload(Post.comments).joinedload(Comment.author),
        joinedload(Post.likes)
    ).join(
        popular_posts_cte,
        Post.id == popular_posts_cte.c.post_id
    ).order_by(
        popular_posts_cte.c.like_count.desc()
    ).limit(num_posts).all()

    print(f"DEBUG (Popular Posts): Raw popular_posts count (from CTE): {len(popular_posts)}")
    print(f"DEBUG (Popular Posts): Raw popular_posts IDs: {[p.id for p in popular_posts]}")

    # --- Step 4: Fallback if no popular posts found (after all filtering) ---
    if not popular_posts:
        # Base query for recent posts, WITHOUT order_by or limit yet
        recent_posts_base_query = Post.query.options(
            joinedload(Post.author),
            joinedload(Post.comments).joinedload(Comment.author),
            joinedload(Post.likes)
        )

        # Apply blocking filters *before* order_by and limit
        recent_posts_filtered_query = apply_blocking_filters_to_query(recent_posts_base_query, current_user_obj)

        # CRITICAL FIX: Assign the result to final_recent_posts before printing
        final_recent_posts = recent_posts_filtered_query.order_by(Post.date_posted.desc()).limit(num_posts).all()

        print(f"DEBUG (Popular Posts): Fallback recent posts count (after blocking filter): {len(final_recent_posts)}")
        print(f"DEBUG (Popular Posts): Fallback recent posts IDs: {[p.id for p in final_recent_posts]}")

        return final_recent_posts # Now return the assigned variable

    return popular_posts

@app.route('/discover')
def discover():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to discover new posts.', 'danger')
        return redirect(url_for('login'))
    
    current_user_for_discover = g.user # Use a clear variable for debug context

    # Get blocked IDs *at the start of the discover route*
    blocked_by_me_ids_discover, blocked_me_ids_discover = get_blocked_user_ids(current_user_for_discover)
    all_blocked_related_ids_discover = blocked_by_me_ids_discover.union(blocked_me_ids_discover)
    print(f"DEBUG (Discover Route): Current User: {current_user_for_discover.username}, ID: {current_user_for_discover.id}")
    print(f"DEBUG (Discover Route): All Blocked Related IDs (from route start): {all_blocked_related_ids_discover}")

    #get recommendations for the current user
    recommended_posts = get_recommendations(g.user.id) # This call should now pass current_user_obj
    
    print(f"DEBUG (Discover Route): Posts received from get_recommendations: {[p.id for p in recommended_posts] if recommended_posts else 'None'}")
    
    #if no specific recommendations, try popular posts as fallback
    # This branch should now also correctly filter due to current_user_obj being passed
    if not recommended_posts:
        print("DEBUG (Discover Route): No recommendations, falling back to popular posts in discover route.")
        recommended_posts = get_popular_posts(num_posts=10, current_user_obj=g.user) # Ensure g.user is passed
        print(f"DEBUG (Discover Route): Fallback posts from get_popular_posts: {[p.id for p in recommended_posts] if recommended_posts else 'None'}")
        
    return render_template('discover.html', posts=recommended_posts, Comment=Comment)           

@app.route('/messages')
def messages_inbox():
    # Ensure the user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view your messages.', 'danger')
        return redirect(url_for('login'))

    current_user = g.user # Keep current_user as g.user for consistency
    current_user_id = current_user.id

    # Get IDs of users blocked by current_user or who have blocked current_user
    blocked_by_me_ids, blocked_me_ids = get_blocked_user_ids(current_user)
    all_blocked_related_ids = blocked_by_me_ids.union(blocked_me_ids)

    # Fetch all messages sent by or received by the current user.
    # Eager load sender, receiver, and group_chat_obj.
    all_user_messages_query = Message.query.options(
        joinedload(Message.sender),
        joinedload(Message.receiver),
        joinedload(Message.group_chat_obj) # Eager load the associated GroupChat object
    ).filter(
        (Message.sender_id == current_user_id) |
        (Message.receiver_id == current_user_id) |
        # Include messages from groups the current user is a member of
        (Message.group_chat_id.in_(
            db.session.query(GroupMembership.group_id).filter_by(user_id=current_user_id)
        ))
    ).order_by(Message.timestamp.desc())

    # CRITICAL: Filter out messages where either sender or receiver is part of the blocked set
    if all_blocked_related_ids:
        all_user_messages_query = all_user_messages_query.filter(
            # Exclude messages sent by or received by a blocked/blocking user (for direct messages)
            not_(Message.sender_id.in_(all_blocked_related_ids)),
            not_(Message.receiver_id.in_(all_blocked_related_ids)),
            # For group messages, exclude if the group message is from a blocked user
            # This is more complex; for simplicity, if any direct message participant
            # is blocked, we exclude the conversation.
            # Group chat message filtering might require additional logic if you want
            # to show the group but hide specific messages within it.
            # For now, this filters out DMs with blocked users and any group messages
            # if the sender/receiver of that *specific group message* is blocked.
        )
    
    all_user_messages = all_user_messages_query.all()

    conversations = {} # Key: conversation_identifier (e.g., "user_ID" or "group_ID"), Value: dict

    # print(f"DEBUG: Processing {len(all_user_messages)} messages for inbox.") # Optional debug

    for msg in all_user_messages:
        conversation_identifier = None
        conversation_partner_obj = None
        conversation_type = None
        is_unread_status = False # New variable for unread status for the specific conversation

        if msg.group_chat_id: # It's a group message
            conversation_type = 'group'
            conversation_partner_obj = msg.group_chat_obj
            
            # CRITICAL: If this is a group message, check if the SENDER of this message is blocked
            # You might still want the group chat in the list, but not show messages from a blocked user within it.
            # However, the query filter above should largely handle this for the 'sender' of the *message*.
            # If you want to hide the *entire group chat* from the inbox if a *member* is blocked,
            # that's more complex, requiring filtering the group_id. For now, we're filtering messages.

            if conversation_partner_obj:
                conversation_identifier = f"group_{conversation_partner_obj.id}"

                # Fetch the current user's membership for this specific group
                membership = GroupMembership.query.filter_by(
                    user_id=current_user_id,
                    group_id=conversation_partner_obj.id
                ).first()
                
                if membership: # This membership record must exist
                    if membership.last_read_timestamp:
                        # If the last message's timestamp is newer than when the user last read the group
                        if msg.timestamp > membership.last_read_timestamp:
                            is_unread_status = True
                    else:
                        # If last_read_timestamp is NULL, it means the user never opened the group chat
                        # So, any message implies it's unread.
                        is_unread_status = True
                else:
                    print(f"DEBUG: Message {msg.id} in group {msg.group_chat_id} has no membership for user {current_user_id}. Treating as read.")

            else:
                print(f"DEBUG: Group message {msg.id} has no associated group_chat_obj. Skipping.")
                continue

        else: # It's a direct message
            conversation_type = 'direct'
            if msg.sender_id == current_user_id:
                conversation_partner_obj = msg.receiver
            else:
                conversation_partner_obj = msg.sender

            # CRITICAL: If the direct message partner is blocked/blocking, skip this conversation.
            # This is largely handled by the query filter, but acts as a final safeguard.
            if conversation_partner_obj.id in all_blocked_related_ids:
                continue

            if conversation_partner_obj:
                conversation_identifier = f"user_{conversation_partner_obj.id}"
                # --- Reuse existing direct message unread logic ---
                if msg.receiver_id == current_user_id and not msg.is_read:
                    is_unread_status = True
            else:
                print(f"DEBUG: Direct message {msg.id} has no associated sender/receiver obj. Skipping.")
                continue

        if conversation_identifier and conversation_partner_obj:
            # If this is the first (most recent) message we've encountered for this conversation,
            # or if an older message for the same conversation is unread, ensure the conversation remains unread.
            if conversation_identifier not in conversations:
                conversations[conversation_identifier] = {
                    'type': conversation_type,
                    'partner': conversation_partner_obj,
                    'last_message': msg,
                    'is_unread': is_unread_status # Initial unread status
                }
            elif is_unread_status: # If we find an unread message, mark the conversation as unread
                conversations[conversation_identifier]['is_unread'] = True


    # Convert the dictionary values to a list and sort by the latest message's timestamp
    # This ensures the most recently active conversations appear at the top of the inbox
    inbox_list = sorted(
        conversations.values(),
        key=lambda conv: conv['last_message'].timestamp,
        reverse=True
    )

    return render_template('inbox.html', inbox_list=inbox_list)

@app.route('/messages/<username>', methods=['GET', 'POST'])
def chat_conversation(username):
    # ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view messages.', 'danger')
        return redirect(url_for('login'))
    
    # find the other user in this conversation by username
    other_user = User.query.filter_by(username=username).first_or_404() 
    current_user = g.user # Keep current_user as g.user for consistency

    # CRITICAL: Check if either user is blocked by the other
    if current_user.is_blocking(other_user) or other_user.is_blocking(current_user):
        flash(f'You cannot chat with {other_user.username} due to blocking settings.', 'danger')
        return redirect(url_for('messages_inbox'))

    # prevent messaging oneself
    if other_user.id == current_user.id: # Use current_user
        flash('You cannot message yourself. To see your own posts, visit My Account', 'warning')
        return redirect(url_for('messages_inbox'))
    
    current_user_id = current_user.id # Use current_user
    other_user_id = other_user.id
    
    # fetch all messages exchanged between the current user and the other user
    # messages must be displayed according to timestamp (ascending)
    messages = Message.query.options(
        joinedload(Message.sender),
        joinedload(Message.receiver)
    ).filter(
        # messages from current_user to other_user or from other_user to current_user
        ((Message.sender_id == current_user_id ) & (Message.receiver_id == other_user_id)) |
        ((Message.sender_id == other_user_id) & (Message.receiver_id == current_user_id))
    ).order_by(Message.timestamp.asc()).all()
    
    # mark all messages received by the current user from the other user as read
    # this happens when the current user opens the chat
    unread_messages = Message.query.filter_by(
        sender_id=other_user_id, # messages sent by other user
        receiver_id=current_user_id, # messages received by the current user
        is_read=False # that are current unread
    )
    for msg in unread_messages:
        msg.is_read = True
    db.session.commit()
    
    # handle POST request (sending a new message)
    if request.method == 'POST':
        content = request.form.get('message_content')
        if not content:
            flash('Message cannot be empty.', 'danger')
            return redirect(url_for('chat_conversation', username=username))
        
        # create new message object
        new_message = Message(
            sender_id=current_user_id,
            receiver_id=other_user_id,
            content=content.strip()
        )
        db.session.add(new_message)
        try:
            db.session.commit()
            # no flash message here usually, as it clutters chat; rely on content showing up
            return redirect(url_for('chat_conversation', username=username))
        except Exception as e:
            db.session.rollback()
            flash(f'Error sending message: {e}', 'danger')
            
    return render_template('chat.html', other_user=other_user, messages=messages)

@app.route('/comment/<int:post_id>', methods=['POST'])
def add_comment(post_id):
    #ensure user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to comment on posts.', 'danger')
        return redirect(url_for('login'))
    
    #get post being commented on
    post = Post.query.get_or_404(post_id)
    
    #get comment from the form
    comment_content = request.form.get('comment_content')
    
    if not comment_content:
        flash('Comment cannot be empty.', 'danger')
        return redirect(request.referrer or url_for('dashboard'))

    #create a new comment instance
    new_comment = Comment(
        content=comment_content.strip(),
        user_id=g.user.id,
        post_id=post.id
    )
    
    db.session.add(new_comment)
    try:
        db.session.commit()
        flash('Your comment has been added!', 'success')
    except Exception as e:
        db.session.rollback()  
        flash(f'An error occurred while adding your comment {e}', 'danger')
        
    #redirect back to the page the user was on
    return redirect(request.referrer or url_for('dashboard'))      

@app.route('/like_comment/<int:comment_id>', methods=['POST'])
def like_comment(comment_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to like comments', 'danger')
        return redirect(url_for('login'))
    
    #get comment or return as ERROR
    comment = Comment.query.get_or_404(comment_id)
    
    #check if the current user has already liked this comment
    if comment.has_user_liked(g.user):
        flash('You have already liked this comment', 'info')
    else:
        #create a new CommentLike entry and add it to the database
        comment_like = CommentLike(user_id=g.user.id, comment_id=comment.id)    
        db.session.add(comment_like)
        try:
            db.session.commit()
            flash('Comment liked!', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error liking comment {e}', 'danger')
            
    return redirect(request.referrer or url_for('dashboard'))   

@app.route('/unlike_comment/<int:comment_id>', methods=['POST'])
def unlike_comment(comment_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to unlike comments.', 'danger')
        return redirect(url_for('login'))

    comment = Comment.query.get_or_404(comment_id)

    #find the specific CommentLike entry by this user for this comment
    comment_like = comment.likes.filter_by(user_id=g.user.id).first()
    
    if comment_like:
        db.session.delete(comment_like)
        try:
            db.session.commit()
            flash('Comment unliked.', 'info')
        except Exception as e:
            db.session.rollback()
            flash(f'Error unliking comment: {e}', 'danger')
    else:
        flash('You have not liked this comment.', 'info')
        
    return redirect(request.referrer or url_for('dashboard'))    
    
# In your app.py, find your @app.route('/create_group_chat') function:

@app.route('/create_group_chat', methods=['GET', 'POST'])
def create_group_chat():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to create a group chat.', 'danger')
        return redirect(url_for('login'))

    if request.method == 'POST':
        group_name = request.form.get('group_name').strip()
        members_str = request.form.get('members').strip()

        if not group_name:
            flash('Group name cannot be empty.', 'danger')
            return redirect(url_for('create_group_chat'))

        member_usernames = [u.strip() for u in members_str.split(',') if u.strip()]
        
        # Ensure the creator is always a member
        if g.user.username not in member_usernames:
            member_usernames.append(g.user.username)

        members_to_add = []
        invalid_members = []
        for username in member_usernames:
            user = User.query.filter_by(username=username).first()
            if user:
                members_to_add.append(user)
            else:
                invalid_members.append(username)
        
        if invalid_members:
            flash(f"The following users were not found: {', '.join(invalid_members)}. Group not created.", 'danger')
            return redirect(url_for('create_group_chat'))

        # Check for group size limit (e.g., up to 8 people as requested, including creator)
        if len(members_to_add) > 8:
            flash('Group chat cannot exceed 8 members (including yourself).', 'danger')
            return redirect(url_for('create_group_chat'))
        if len(members_to_add) < 2:
            flash('Group chat must have at least 2 members (including yourself).', 'danger')
            return redirect(url_for('create_group_chat'))

        new_group_chat = GroupChat(name=group_name, creator_id=g.user.id)
        db.session.add(new_group_chat)
        
        try:
            db.session.flush() # Flush to get the new_group_chat.id before committing memberships

            # Add memberships
            for member_user in members_to_add:
                membership = GroupMembership(user_id=member_user.id, group_id=new_group_chat.id)
                db.session.add(membership)
            
            db.session.commit()
            flash(f"Group chat '{group_name}' created successfully with {len(members_to_add)} members!", 'success')
            return redirect(url_for('group_chat_conversation', group_id=new_group_chat.id))
        except Exception as e:
            db.session.rollback()
            flash(f'An error occurred while creating the group chat: {e}', 'danger')
            return redirect(url_for('create_group_chat'))

    return render_template('create_group_chat.html')                                    

@app.route('/group_messages/<int:group_id>', methods=['GET', 'POST'])
def group_chat_conversation(group_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view group messages.', 'danger')
        return redirect(url_for('login'))

    group_chat = GroupChat.query.get_or_404(group_id)

    # Check if the current user is a member of this group chat
    # To check membership efficiently with a dynamic relationship:
    is_member = group_chat.members.filter(User.id == g.user.id).first() is not None
    if not is_member:
        flash('You are not a member of this group chat.', 'danger')
        return redirect(url_for('messages_inbox'))

    # Find the specific GroupMembership record for the current user and this group
    membership = GroupMembership.query.filter_by(
        user_id=g.user.id,
        group_id=group_chat.id
    ).first()

    if membership: # This should always exist if the user is a member
        membership.last_read_timestamp = datetime.utcnow() # Update to current time
        try:
            db.session.commit()
            # print(f"DEBUG: Updated last_read_timestamp for user {g.user.username} in group {group_chat.name}") # Optional debug
        except Exception as e:
            db.session.rollback()

    # Fetch all messages for this group chat, ordered chronologically
    messages = Message.query.options(
        joinedload(Message.sender)
    ).filter(
        Message.group_chat_id == group_chat.id
    ).order_by(Message.timestamp.asc()).all()

    if request.method == 'POST':
        content = request.form.get('message_content')
        if not content:
            flash('Message cannot be empty.', 'danger')
            return redirect(url_for('group_chat_conversation', group_id=group_id))

        new_message = Message(
            sender_id=g.user.id,
            group_chat_id=group_chat.id,
            content=content.strip()
        )
        db.session.add(new_message)
        try:
            db.session.commit()
            # When a message is sent, the sender automatically "reads" it by being in the chat
            if membership:
                membership.last_read_timestamp = datetime.utcnow()
                db.session.commit() # Commit again for the updated timestamp
            return redirect(url_for('group_chat_conversation', group_id=group_chat.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error sending message: {e}', 'danger')

    return render_template('group_chat.html', group_chat=group_chat, messages=messages)

@app.route('/followers/<username>')
def followers_list(username):
    # ensure user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view follower lists.', 'danger')
        return redirect(url_for('login'))

    user = User.query.filter_by(username=username).first_or_404() # Keep 'user' as the profile being viewed
    current_user = g.user # Get the logged-in user

    # Get all potential followers first (InstrumentedList)
    all_followers = user.followers # Keep 'user.followers'

    # Get IDs of users blocked by current_user or who have blocked current_user
    blocked_by_me_ids, blocked_me_ids = get_blocked_user_ids(current_user)
    all_blocked_related_ids = blocked_by_me_ids.union(blocked_me_ids)

    # CRITICAL: Filter them in Python
    filtered_followers = []
    for follower_user_obj in all_followers: # Iterate using a new variable to avoid name conflict
        if follower_user_obj.id not in all_blocked_related_ids:
            filtered_followers.append(follower_user_obj)
            
    return render_template('followers_list.html', user=user, followers=filtered_followers) # Pass 'user' and 'followers'

@app.route('/following/<username>')
def following_list(username):
    # ensure user is logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view following lists.', 'danger')
        return redirect(url_for('login'))
    
    user = User.query.filter_by(username=username).first_or_404() # Keep 'user' as the profile being viewed
    current_user = g.user # Get the logged-in user
    
    # Get all potential following users (InstrumentedList)
    all_following = user.following # Keep 'user.following'

    # Get IDs of users blocked by current_user or who have blocked current_user
    blocked_by_me_ids, blocked_me_ids = get_blocked_user_ids(current_user)
    all_blocked_related_ids = blocked_by_me_ids.union(blocked_me_ids)

    # CRITICAL: Filter them in Python
    filtered_following = []
    for following_user_obj in all_following: # Iterate using a new variable to avoid name conflict
        if following_user_obj.id not in all_blocked_related_ids:
            filtered_following.append(following_user_obj)
            
    return render_template('following_list.html', user=user, following=filtered_following) # Pass 'user' and 'following'

@app.route('/create_story', methods=['GET', 'POST'])
def create_story():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to create a story', 'danger')
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        media_file_obj = request.files.get('media_file')
        caption = request.form.get('caption')
        media_filename = None 
        
        # A media file (image or video) is required for a story
        if not media_file_obj or media_file_obj.filename == '':
            flash('A media file (image or video) is required for a story', 'danger')
            return redirect(url_for('create_story'))
        
        if allowed_file(media_file_obj.filename):
            filename = secure_filename(media_file_obj.filename)
            file_extension = filename.rsplit('.', 1)[1].lower()
            # Generate a unique filename for the story media
            unique_filename = f"story_{g.user.id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}.{file_extension}"
            filepath = os.path.join(app.config['POST_MEDIA_FOLDER'], unique_filename) # Using existing POST_MEDIA_FOLDER

            try:
                media_file_obj.save(filepath)
                media_filename = unique_filename
            except Exception as e:
                flash(f"Error saving file: {e}", 'danger')
                return redirect(url_for('create_story'))
        else:
            flash('Invalid file type for story media. Allowed: ' + ', '.join(app.config['ALLOWED_EXTENSIONS']), 'danger')
            return redirect(url_for('create_story'))

        # Create new story instance
        # Ensure your Story model has the 'sticker_data' column.
        new_story = Story(user_id=g.user.id, media_file=media_filename, caption=caption)
        db.session.add(new_story)
        
        try:
            db.session.commit()
            flash('Your story has been published!', 'success')
            # Redirect to dashboard or, eventually, the story viewer
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'An error occurred while publishing your story: {e}', 'danger')
            return redirect(url_for('create_story'))
        
    # For GET request, render the story creation form
    return render_template('create_story.html')
    
@app.route('/stories/<username>')
def view_stories(username):
    #ensure user is logged in to view stories
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view stories.', 'danger')
        return redirect(url_for('login'))
    
    #find the user whose stories are to be viewed
    story_author = User.query.filter_by(username=username).first_or_404()
    
    #get the next url from query parameters
    next_url = request.args.get('next_url', url_for('dashboard'))
    
    #this will tell the viewer which story to start on. using -1 to start on last story
    start_story_index = request.args.get('story_index', type=int, default=0)
    
    #get launched_from_dashboard flag from query parameters
    launched_from_dashboard = request.args.get('launched_from_dashboard', 'false').lower() == 'true'
    
    #get the entire dashboard story reel for global navigation
    global_story_reel_data = get_dashboard_story_reel_data(g.user)
    
    now = datetime.utcnow()
    #fetch all active stories for this author, ordered by timestamp (oldest first)
    stories = Story.query.options(joinedload(Story.author)).filter(
        Story.user_id == story_author.id,
        Story.expires_at > now 
    ).order_by(Story.timestamp.asc()).all()
    
    if not stories:
        flash(f"{username} has no active stories right now.", 'info')
        return redirect(next_url) # <--- CRITICAL FIX
    
    if start_story_index == -1: # If -1 passed, set to the index of the last story
        start_story_index = len(stories) - 1
    elif not (0 <= start_story_index < len(stories)): # Ensure it's a valid index
        start_story_index = 0 # Default to the first story if invalid
    
    # CRITICAL FIX: Mark stories as viewed for the current user (INCLUDING THEIR OWN)
    for story in stories:
        existing_view = StoryView.query.filter_by(
            user_id=g.user.id, # Use current_user
            story_id=story.id
        ).first()

        if existing_view:
            existing_view.viewed_at = datetime.utcnow()
        else:
            new_view = StoryView(user_id=g.user.id, story_id=story.id)
            db.session.add(new_view)
        
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"ERROR: Could not record story views for {g.user.username}: {e}") # Use current_user
                
    return render_template('story_viewer.html', 
                           story_author=story_author, 
                           stories=stories, 
                           next_url=next_url, 
                           global_story_reel_data=global_story_reel_data,
                           start_story_index=start_story_index,
                           launched_from_dashboard=launched_from_dashboard)
    
@app.route('/story_viewers/<int:story_id>')
def story_viewers(story_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to view story insights.', 'danger')
        return redirect(url_for('login'))
    
    #fetch the specific story, or return 404 if not found
    story = Story.query.options(joinedload(Story.author)).get_or_404(story_id)
    
    #ensure the logged-in user is the author of the story
    if story.author.id != g.user.id:
        flash('You are not authorized to view viewers for this story.', 'danger')
        return redirect(url_for('dashboard'))
    
    #fetch all views for this specific story, eager load the viewer's User object
    viewers = StoryView.query.options(joinedload(StoryView.viewer)).filter_by(story_id=story.id).order_by(StoryView.viewed_at.desc()).all()

    return render_template('story_viewers.html', story=story, viewers=viewers)

@app.route('/delete_story/<int:story_id>', methods=['POST'])
def delete_story(story_id):
    #ensure user logged in
    if 'user_id' not in session or g.user is None:
        flash('Please log in to delete stories.', 'danger')
        return redirect(url_for('login'))
    
    #fetch story
    story = Story.query.get_or_404(story_id)
    
    #check if the logged-in user is the author of the story
    if story.user_id != g.user.id:
        flash('You are not authorized to delete this story.', 'danger')
        return redirect(url_for('dashboard'))
    
    try:
        db.session.delete(story)
        db.session.commit()
        
        # CRITICAL FIX: Expire the User object from the session.
        # This forces SQLAlchemy to reload its relationships (like 'stories' count)
        # when get_dashboard_story_reel_data is called next.
        db.session.expire(g.user) 

        flash('Your story has been deleted!', 'success')
        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        flash(f'An error occurred while deleting your story. {e}', 'danger')
        return redirect(url_for('dashboard'))    
    
@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))

    user = g.user # Get the current logged-in user

    if request.method == 'POST':
        action = request.form.get('action') # Hidden field to identify which form was submitted

        if action == 'change_password':
            current_password = request.form.get('current_password')
            new_password = request.form.get('new_password')
            confirm_new_password = request.form.get('confirm_new_password')

            if not check_password_hash(user.password_hash, current_password):
                flash('Incorrect current password.', 'danger')
            elif new_password != confirm_new_password:
                flash('New password and confirmation do not match.', 'danger')
            else:
                try:
                    user.password_hash = generate_password_hash(new_password)
                    db.session.commit()
                    flash('Your password has been changed successfully!', 'success')
                    return redirect(url_for('settings')) # Redirect to GET to prevent form resubmission
                except Exception as e:
                    db.session.rollback()
                    flash(f'An error occurred: {e}', 'danger')

        elif action == 'change_email':
            new_email = request.form.get('new_email').strip()
            password_confirm = request.form.get('password_confirm_email') # Password to confirm identity

            if not check_password_hash(user.password_hash, password_confirm):
                flash('Incorrect password to change email.', 'danger')
            elif not new_email:
                flash('Email address cannot be empty.', 'danger')
            elif not re.match(r"[^@]+@[^@]+\.[^@]+", new_email): # Basic email format validation
                 flash('Please enter a valid email address.', 'danger')
            elif User.query.filter_by(email=new_email).first(): # Check if email already exists
                flash('This email address is already registered to another account.', 'danger')
            else:
                try:
                    user.email = new_email
                    db.session.commit()
                    flash('Your email address has been updated successfully!', 'success')
                    return redirect(url_for('settings'))
                except Exception as e:
                    db.session.rollback()
                    flash(f'An error occurred: {e}', 'danger')

        elif action == 'delete_account':
            password_confirm_delete = request.form.get('password_confirm_delete')

            if not check_password_hash(user.password_hash, password_confirm_delete):
                flash('Incorrect password to delete account.', 'danger')
            else:
                try:
                    # Rely on cascade="all, delete-orphan" defined in your User model relationships
                    # (e.g., for posts, likes, comments, stories, etc.)
                    db.session.delete(user)
                    db.session.commit()
                    flash('Your account has been deleted successfully.', 'info')
                    session.clear() # Clear session after account deletion
                    return redirect(url_for('home')) # Redirect to home or login page
                except Exception as e:
                    db.session.rollback()
                    flash(f'An error occurred: {e}', 'danger')
                    
        print(f"DEBUG (Settings): Subscription Period End = {user.subscription.current_period_end}")            

    return render_template('settings.html', user=user)        
    
#Display Saved Posts
@app.route('/saved_posts')
def saved_posts():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    user = g.user
    
    # Fetch SavedPost entries for the current user,
    # eagerly load the associated Post and its Author, Likes, and Comments
    saved_items = SavedPost.query.options(
        joinedload(SavedPost.post).joinedload(Post.author), # Post and its author
        joinedload(SavedPost.post).joinedload(Post.likes), # Post's likes
        joinedload(SavedPost.post).joinedload(Post.comments).joinedload(Comment.author) # Post's comments and their authors
    ).filter_by(user_id=user.id).order_by(SavedPost.timestamp.desc()).all() # Order by when they were saved

    # Extract the actual Post objects from the SavedPost items
    # This creates a list of Post objects that can be iterated in the template
    posts = [item.post for item in saved_items]

    return render_template('saved_posts.html', posts=posts, Comment=Comment) # Pass Comment model for template

#Save a Post
@app.route('/save_post/<int:post_id>', methods=['POST'])
def save_post(post_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    post = Post.query.get_or_404(post_id)
    user = g.user

    # Check if the post is already saved by this user
    if user.has_saved_post(post):
        flash('Post is already saved.', 'info')
    else:
        new_saved_post = SavedPost(user_id=user.id, post_id=post.id)
        db.session.add(new_saved_post)
        try:
            db.session.commit()
            flash('Post saved successfully!', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error saving post: {e}', 'danger')
    
    # Redirect back to the page the user came from, or dashboard as fallback
    return redirect(request.referrer or url_for('dashboard'))

#Unsave a Post
@app.route('/unsave_post/<int:post_id>', methods=['POST'])
def unsave_post(post_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    post = Post.query.get_or_404(post_id)
    user = g.user

    saved_item = SavedPost.query.filter_by(user_id=user.id, post_id=post.id).first()

    if saved_item:
        db.session.delete(saved_item)
        try:
            db.session.commit()
            flash('Post unsaved successfully!', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error unsaving post: {e}', 'danger')
    else:
        flash('Post was not found in your saved items.', 'info')
    
    # Redirect back to the page the user came from, or dashboard as fallback
    return redirect(request.referrer or url_for('dashboard'))
    
#Blocked Users Page (List & Search for Blocking)
@app.route('/blocked_users', methods=['GET', 'POST'])
def blocked_users():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    user = g.user
    
    # Get current list of blocked users by the current user
    # Eager load the blocked_user object for display
    current_blocked_users_relations = Block.query.options(
        joinedload(Block.blocked_user)
    ).filter_by(blocker_id=user.id).order_by(Block.timestamp.desc()).all()
    
    current_blocked_users = [block.blocked_user for block in current_blocked_users_relations]

    search_query = request.args.get('query', '').strip()
    search_results = []

    if search_query:
        # Search for users by username, excluding current user and already blocked users
        search_results = User.query.filter(
            User.username.ilike(f'%{search_query}%'), # Case-insensitive search
            User.id != user.id, # Cannot block self
            ~User.id.in_([b_user.id for b_user in current_blocked_users]) # Exclude already blocked users
        ).order_by(User.username.asc()).all()

    return render_template(
        'blocked_users.html',
        current_blocked_users=current_blocked_users,
        search_results=search_results,
        search_query=search_query
    )

#Block a User
@app.route('/block_user/<int:user_id>', methods=['POST'])
def block_user(user_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to block users.', 'danger') # Adjusted message
        return redirect(url_for('login'))
    
    user_to_block = User.query.get_or_404(user_id)
    current_user = g.user

    if current_user.id == user_to_block.id:
        flash('You cannot block yourself.', 'danger')
        return redirect(request.referrer or url_for('blocked_users'))

    if current_user.is_blocking(user_to_block): # This method is on User model
        flash(f'{user_to_block.username} is already blocked.', 'info')
    else:
        new_block = Block(blocker_id=current_user.id, blocked_id=user_to_block.id)
        db.session.add(new_block)
        
        try:
            # Step 1: Unfollow the user if currently following
            # This relies on your User.following relationship being correctly configured
            # and allowing 'remove' operation (typically lazy='subquery' or similar).
            if current_user.is_following(user_to_block): # This method is on User model
                current_user.following.remove(user_to_block) # Removes the association

            # Step 2: Delete direct messages between blocker and blocked user
            db.session.query(Message).filter(
                (Message.sender_id == current_user.id) & (Message.receiver_id == user_to_block.id) |
                (Message.sender_id == user_to_block.id) & (Message.receiver_id == current_user.id)
            ).delete(synchronize_session='fetch') # 'fetch' ensures objects are loaded and then deleted

            db.session.commit() # Commit the new block, unfollow (if applicable), and message deletions

            flash(f'{user_to_block.username} has been blocked, unfollowed, and direct messages deleted.', 'success')

        except Exception as e:
            db.session.rollback()
            flash(f'Error blocking user: {e}', 'danger')
            print(f"Error blocking user: {e}") # For server-side debugging

    return redirect(request.referrer or url_for('blocked_users'))

#Unblock a User
@app.route('/unblock_user/<int:user_id>', methods=['POST'])
def unblock_user(user_id):
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    user_to_unblock = User.query.get_or_404(user_id)
    current_user = g.user

    block_relation = Block.query.filter_by(
        blocker_id=current_user.id,
        blocked_id=user_to_unblock.id
    ).first()

    if block_relation:
        db.session.delete(block_relation)
        try:
            db.session.commit()
            flash(f'{user_to_unblock.username} has been unblocked.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error unblocking user: {e}', 'danger')
    else:
        flash(f'{user_to_unblock.username} is not currently blocked.', 'info')
    
    return redirect(request.referrer or url_for('blocked_users'))    
    
#Page to describe verification and initiate checkout
@app.route('/get_checkmark')
def get_checkmark():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    user = g.user
    subscription_status = None
    
    if user.subscription:
        subscription_status = user.subscription.status
        if subscription_status == 'active':
            flash('You are already a verified user! Your subscription is active.', 'info')
        elif subscription_status == 'canceled':
            flash('Your subscription is canceled. You can resubscribe to regain verified status.', 'info')
        # Add other statuses as needed
    
    return render_template(
        'get_checkmark.html', 
        user=user, 
        stripe_publishable_key=app.config['STRIPE_PUBLISHABLE_KEY'],
        verified_price_id=app.config['VERIFIED_PRICE_ID'],
        subscription_status=subscription_status
    )
    
#Create Stripe Checkout Session
@app.route('/create-checkout-session', methods=['POST'])
def create_checkout_session():
    if 'user_id' not in session or g.user is None:
        # It's better to return JSON error here since frontend expects JSON
        return jsonify(error="Please log in to access settings."), 401
    
    user = g.user

    # If user already has an active subscription, return JSON error
    if user.is_verified and user.subscription and user.subscription.status == 'active':
        return jsonify(error='You are already verified!'), 400

    try:
        checkout_session = stripe.checkout.Session.create(
            customer_email=user.email,
            line_items=[
                {
                    'price': app.config['VERIFIED_PRICE_ID'],
                    'quantity': 1,
                },
            ],
            mode='subscription',
            # success_url and cancel_url still needed for Stripe's side
            success_url=url_for('get_checkmark_success', _external=True) + '?session_id={CHECKOUT_SESSION_ID}',
            cancel_url=url_for('get_checkmark', _external=True),
            metadata={
                'user_id': user.id,
            }
        )
        print(f"DEBUG (Stripe): Checkout session created. Returning URL: {checkout_session.url}")
        # CRITICAL FIX: Return the URL as JSON, not a redirect
        return jsonify(url=checkout_session.url) # This sends JSON to the frontend
    except Exception as e:
        # If an error occurs (e.g., invalid price ID, API key), return JSON error
        print(f"DEBUG (Stripe Error): Exception during checkout session creation: {e}")
        return jsonify(error=f'Failed to initiate checkout: {str(e)}'), 500
    
#Handle successful checkout redirect
@app.route('/get_checkmark_success')
def get_checkmark_success():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to access settings.', 'danger')
        return redirect(url_for('login'))
    
    session_id = request.args.get('session_id')
    if not session_id:
        flash('Payment verification failed. Please try again.', 'danger')
        return redirect(url_for('get_checkmark'))

    try:
        checkout_session = stripe.checkout.Session.retrieve(session_id)
        # This webhook is the *reliable* way to update subscription status.
        # This route is just for showing a success message to the user immediately.
        flash('Payment successful! Your verification status will be updated shortly.', 'success')
        return render_template('get_checkmark_success.html', session_id=session_id)
    except Exception as e:
        flash(f'Error verifying payment session: {e}', 'danger')
        return redirect(url_for('get_checkmark'))

#Stripe Webhook Endpoint (CRITICAL for updating user status)
@app.route('/stripe_webhook', methods=['POST'])
def stripe_webhook():
    payload = request.get_data()
    sig_header = request.headers.get('stripe-signature')
    event = None

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, app.config['STRIPE_WEBHOOK_SECRET']
        )
    except ValueError as e:
        # Invalid payload
        return 'Invalid payload', 400
    except stripe.error.SignatureVerificationError as e:
        # Invalid signature
        return 'Invalid signature', 400

    # Handle the event
    if event['type'] == 'checkout.session.completed':
        session_data = event['data']['object'] # This is the checkout Session object
        user_id = session_data['metadata']['user_id']
        customer_id = session_data['customer']
        subscription_id = session_data.get('subscription') # This is the subscription ID from the session
    
        user = User.query.get(user_id)
        if user:
            user.stripe_customer_id = customer_id
            user.is_verified = True # Mark as verified immediately upon successful checkout
    
            stripe_subscription = None
            current_period_end_val = None # Initialize to None
            sub_price_id = None # Initialize to None
    
            # CRITICAL FIX 1: Retrieve the full Subscription object with expansion
            # This is still the primary source of truth.
            try:
                stripe_subscription = stripe.Subscription.retrieve(
                    subscription_id,
                    expand=['items.data.price', 'latest_invoice.payment_intent'] # Expand for comprehensive data
                )
                # Safely get current_period_end from the retrieved Subscription object
                if hasattr(stripe_subscription, 'current_period_end') and stripe_subscription.current_period_end is not None:
                    current_period_end_val = datetime.fromtimestamp(stripe_subscription.current_period_end)
    
                # CRITICAL FIX 2: Access the price ID from the expanded items.
                # Try accessing .data attribute first (standard way).
                if hasattr(stripe_subscription.items, 'data') and stripe_subscription.items.data and len(stripe_subscription.items.data) > 0:
                    sub_price_id = stripe_subscription.items.data[0].price.id
                    print("DEBUG: Price ID retrieved from stripe_subscription.items.data (standard access).")
                else:
                    # Fallback if .items.data is problematic - explicitly list subscription items
                    print("DEBUG: stripe_subscription.items.data failed or empty. Falling back to stripe.SubscriptionItem.list().")
                    try:
                        # This should be stripe.SubscriptionItem.list, not stripe.Subscription.list_line_items
                        # Also, ensure it's called with 'subscription' argument
                        list_items_response = stripe.SubscriptionItem.list(
                            subscription=stripe_subscription.id,
                            limit=1 # Only need the first one's price
                        )
                        if list_items_response and list_items_response.data and len(list_items_response.data) > 0:
                            sub_price_id = list_items_response.data[0].price.id
                            print("DEBUG: Price ID retrieved from stripe.SubscriptionItem.list() fallback.")
                        else:
                            print(f"Webhook Error (price_id): No line items found via stripe.SubscriptionItem.list for {subscription_id}.")
                    except Exception as e:
                        print(f"Webhook Error (price_id fallback): Failed to list subscription items via SubscriptionItem.list: {e}")
                        # Final fallback: try getting price_id directly from the checkout.session.completed event's line_items if possible (less reliable)
                        if 'line_items' in session_data and session_data['line_items'] and len(session_data['line_items'].data) > 0:
                            sub_price_id = session_data['line_items'].data[0]['price']['id']
                            print(f"DEBUG: Price ID retrieved from checkout session line_items fallback.")
    
    
            except stripe.error.StripeError as e:
                print(f"Webhook Error: Failed to retrieve subscription {subscription_id} for user {user_id}: {e}")
                db.session.rollback()
                return jsonify(error=f"Failed to retrieve subscription: {e.user_message}"), 400
            except Exception as e: # Catch any other errors during retrieval/parsing
                print(f"Webhook Error: Unexpected error during subscription retrieval/parsing {subscription_id}: {e}")
                print(f"DEBUG: Type of stripe_subscription.items: {type(stripe_subscription.items)}")
                print(f"DEBUG: Content of stripe_subscription.items: {stripe_subscription.items}")
                db.session.rollback()
                return jsonify(error=f"Unexpected error in webhook: {str(e)}"), 500
    
            # We add one month to the current timestamp to get the end date
            subscription_start_time = datetime.fromtimestamp(event['created'])
            calculated_period_end = subscription_start_time + relativedelta(months=1)
            current_period_end_val = calculated_period_end
    
            # Assign values to DB model, using defaults if not found
            sub = Subscription.query.filter_by(user_id=user.id).first()
            if not sub:
                sub = Subscription(user_id=user.id)
    
            sub.stripe_subscription_id = stripe_subscription.id if stripe_subscription else subscription_id
            sub.stripe_price_id = sub_price_id
            sub.status = stripe_subscription.status if stripe_subscription else 'active'
            sub.current_period_end = current_period_end_val
    
            db.session.add(sub)
    
            try:
                db.session.commit()
                print(f"User {user.username} (ID: {user.id}) verified and subscription {sub.stripe_subscription_id} saved.")
            except Exception as e:
                db.session.rollback()
                print(f"Webhook Error: DB commit failed for user {user.username} subscription {sub.stripe_subscription_id}: {e}")
                return jsonify(error="DB update failed"), 500
    
        else:
            print(f"Webhook Error: User {user_id} not found for checkout.session.completed.")
    
        return jsonify(success=True), 200 # Ensure this is always returned
    
    # --- For customer.subscription.updated event type ---
    # Apply similar fixes here for robustness, esp. for current_period_end and items.
    elif event['type'] == 'customer.subscription.updated':
        subscription_event_data = event['data']['object'] # This is the data from the webhook event
    
        user = User.query.filter_by(stripe_customer_id=subscription_event_data['customer']).first()
        if user:
            stripe_subscription_full = None
            current_period_end_val = None
            sub_price_id = None # For updated price ID
    
            # Try to get details from event data first
            status_from_event = subscription_event_data.get('status')
            current_period_end_from_event = subscription_event_data.get('current_period_end')
            if current_period_end_from_event is not None:
                 current_period_end_val = datetime.fromtimestamp(current_period_end_from_event)
    
            # Retrieve full object for robustness, even if event data has some details
            try:
                stripe_subscription_full = stripe.Subscription.retrieve(
                    subscription_event_data['id'],
                    expand=['items.data.price'] # Expand items for consistent price ID access
                )
                # Override with retrieved data if available and complete
                if hasattr(stripe_subscription_full, 'current_period_end') and stripe_subscription_full.current_period_end is not None:
                    current_period_end_val = datetime.fromtimestamp(stripe_subscription_full.current_period_end)
    
                # Get price ID from full subscription object
                if hasattr(stripe_subscription_full, 'items') and hasattr(stripe_subscription_full.items, 'data') and len(stripe_subscription_full.items.data) > 0:
                    sub_price_id = stripe_subscription_full.items.data[0].price.id
    
            except stripe.error.StripeError as e:
                print(f"Webhook Error: Failed to retrieve subscription {subscription_event_data['id']} for update: {e}")
            except Exception as e:
                print(f"Webhook Error: Unexpected error during subscription update retrieval/parsing: {e}")
    
    
            sub = Subscription.query.filter_by(stripe_subscription_id=subscription_event_data['id']).first()
            if sub:
                sub.status = status_from_event if status_from_event else (stripe_subscription_full.status if stripe_subscription_full else sub.status)
                sub.current_period_end = current_period_end_val
                sub.stripe_price_id = sub_price_id if sub_price_id else sub.stripe_price_id
    
                user.is_verified = (sub.status == 'active') or \
                                   (sub.status == 'trialing') or \
                                   (sub.status == 'past_due')
    
                try:
                    db.session.commit()
                    print(f"Subscription for user {user.username} updated to status: {sub.status}")
                except Exception as e:
                    db.session.rollback()
                    print(f"Webhook Error: DB commit failed for subscription update {sub.stripe_subscription_id}: {e}")
                    return jsonify(error="DB update failed"), 500
            else:
                print(f"Webhook Error: Subscription {subscription_event_data['id']} not found in DB for user {user.username}.")
        else:
            print(f"Webhook Error: User with customer ID {subscription_event_data['customer']} not found for subscription update.")
    
        return jsonify(success=True), 200
    # --- For customer.subscription.deleted event type ---
    elif event['type'] == 'customer.subscription.deleted':
        # ... (existing code, ensure robust access to attributes) ...
        subscription_event_data = event['data']['object']
        user = User.query.filter_by(stripe_customer_id=subscription_event_data['customer']).first()
        if user:
            user.is_verified = False # Mark user as unverified
            sub = Subscription.query.filter_by(stripe_subscription_id=subscription_event_data['id']).first() # Use event ID
            if sub:
                db.session.delete(sub)
            try:
                db.session.commit()
                print(f"Subscription {subscription_event_data['id']} deleted for user {user.username}. User unverified.")
            except Exception as e:
                db.session.rollback()
                print(f"Webhook Error: DB commit failed for subscription deletion {subscription_event_data['id']}: {e}")
                return jsonify(error="DB update failed"), 500
        else:
            print(f"Webhook Error: User with customer ID {subscription_event_data['customer']} not found for subscription delete.")
    
        return jsonify(success=True), 200

#User initiates cancellation
@app.route('/cancel_subscription', methods=['POST'])
def cancel_subscription():
    if 'user_id' not in session or g.user is None:
        flash('Please log in to manage your subscription.', 'danger')
        return redirect(url_for('login'))
        
    user = g.user
    
    # Check for an active subscription record in our database first
    if not user.subscription or user.subscription.status != 'active':
        flash('You do not have an active subscription to cancel.', 'danger')
        return redirect(url_for('settings'))

    try:
        # Use a more robust check in Stripe to handle potential non-existent subscriptions
        try:
            stripe.Subscription.delete(user.subscription.stripe_subscription_id)
            
            # The webhook will handle the database update
            flash('Subscription cancellation initiated. Your status will update shortly.', 'success')
        except stripe.error.InvalidRequestError as e:
            # Catch the specific error where the subscription is not found in Stripe
            if 'No such subscription' in str(e):
                # If Stripe says the subscription doesn't exist, we can safely
                # clean up our local database record.
                print(f"DEBUG (Cancellation): Subscription {user.subscription.stripe_subscription_id} not found in Stripe. Cleaning up local DB.")
                user.is_verified = False
                db.session.delete(user.subscription)
                db.session.commit()
                flash('Your subscription was already canceled in Stripe. Local status has been updated.', 'info')
            else:
                # For any other Stripe error, re-raise it
                raise e

    except stripe.error.StripeError as e:
        flash(f'Error cancelling subscription: {e.user_message}', 'danger')
        print(f"Stripe Cancellation Error: {e}")
        db.session.rollback() # Rollback any partial changes
    except Exception as e:
        flash(f'An unexpected error occurred: {e}', 'danger')
        print(f"Unexpected Cancellation Error: {e}")
        db.session.rollback()
    
    return redirect(url_for('settings'))    
    
if __name__ == '__main__':
    app.run(debug=True) #run the flask development server
