/* $Id: calcSchedule.C,v 1.8 2003-01-13 04:34:29 fateneja Exp $ */
/* File sections:
 * Service: constructors, destructors
 * Preproc: functions directly related to preprocessing of input
 *          prior to solution 
 * Solution: functions directly related to the solution of a (sub)problem
 * Utility: advanced member access such as searching and counting 
 * List: maintenance of lists or arrays of objects
 */

#include "calcSchedule.h"
#include "calcScheduleT.h"
#include "PulseHistory.h"

#include "History.h"


/***************************
 ********* Service *********
 **************************/

/** When called with no arguments, this constructor makes an empty
    object with various members set to 0 or NULL except:
    calcSchedule::D is set to an Identity matrix of size 0, and
    calcSchedule::fluxCode is initialized to -1.  Otherwise,
    calcSchedule::nItems is initialized with the argument and
    storage is allocated for the calcSchedule::nItems pointers in
    calcSchedule::subSched. (TYPE A in description above.) */
calcSchedule::calcSchedule(int numItems)
{
  setCode = 0;
  history = NULL;
  ownsHistory = false;
  ownsSubScheds = true;
  delay = 0;
  fluxCode = -1;
  opTime = 0;
  subSched = NULL;

  nItems = numItems;
  if (nItems>0)
    {
      subSched = new calcSchedule*[nItems];
      memCheck(subSched,"calcSchedule::calcSchedule(...) constructor: subSched");

      for (int itemNum=0;itemNum<nItems;itemNum++)
	subSched[itemNum] = NULL;
    }

}

/** Copies everything on a member-by-member basis except 'subSched'
    which is copied on an element-by-element basis.  Note that each
    pointer of 'subSched' is copied, and not the objects which each
    of the pointers points to. */
calcSchedule::calcSchedule(const calcSchedule& c)
{
  setCode = c.setCode;
  nItems = c.nItems;
  
  delay = c.delay;
  D = c.D;
  /* a history that the original owns is copied, so that each object
     owns its own */
  ownsHistory = c.ownsHistory;
  history = c.history;
  if (ownsHistory)
    {
      history = new PulseHistory(*c.history);
      memCheck(history,"calcSchedule::calcSchedule(...) copy constructor: history");
    }

  opTime = c.opTime;
  fluxCode = c.fluxCode;
  ownsSubScheds = c.ownsSubScheds;
  subSched = NULL;
  
  if (nItems>0)
    {  
      subSched = new calcSchedule*[nItems];
      memCheck(subSched,
	       "calcSchedule::calcSchedule(...) copy constructor: subSched");
    
      for (int itemNum=0;itemNum<nItems;itemNum++)
	subSched[itemNum] = c.subSched[itemNum];
    }
}  

/** The primary characteristics of a single pulse calcSchedule object
    are that the 'nItems' is set to 0, and 'fluxCode' and 'opTime'
    are set.  (TYPE B-0 in description above.) */
calcSchedule::calcSchedule(double td, double pulseTime, History* hist,
			   int fluxNum)
{
  setCode = 0;
  nItems = 0;

  delay = td;
  history = hist->getCalcHist();
  ownsHistory = false;
  opTime = pulseTime;
  fluxCode = fluxNum;
  subSched = NULL;
  ownsSubScheds = true;

}

/** The primary characteristics of this kind of calcSchedule object
    are that 'nItems' is set to 1, 'subSched' has dimension 1, and
    its first/only element points to the subsequent calcSchedule
    object. (TYPE B-1 in class description.) */
calcSchedule::calcSchedule(double td, History* hist, calcSchedule* schedItem)
{
  setCode = 0;
  nItems = 1;

  delay = td;
  history = hist->getCalcHist();
  ownsHistory = false;
  opTime = -1;
  fluxCode = -1;
  subSched = new calcSchedule*[1];
  memCheck(subSched,"calcSchedule::calcSchedule(...) constructor: subSched");
  /* schedItem belongs to the Schedule object it was made for */
  subSched[0] = schedItem;
  ownsSubScheds = false;

}

/** Deletes the storage for 'subSched' pointers, the objects they
    point to if this object owns them (see 'ownsSubScheds'), and
    'history' if this object owns it (see 'ownsHistory'). */
calcSchedule::~calcSchedule()
{
  int itemNum;

  if (ownsSubScheds)
    for (itemNum=0;itemNum<nItems;itemNum++)
      delete subSched[itemNum];
  delete[] subSched;

  if (ownsHistory)
    delete history;
}

/** The correct implementation of this operator must ensure that
    previously allocated space is returned to the free store before
    allocating new space into which to copy the object.  Note that
    each pointer of 'subSched' is copied, and not the objects which
    each of the pointers points to. */
calcSchedule& calcSchedule::operator=(const calcSchedule& c)
{
  if (this == &c)
    return *this;

  setCode = c.setCode;

  delay = c.delay;
  D = c.D;
  if (ownsHistory)
    delete history;
  ownsHistory = c.ownsHistory;
  history = c.history;
  if (ownsHistory)
    {
      history = new PulseHistory(*c.history);
      memCheck(history,"calcSchedule::operator=(...): history");
    }
  opTime = c.opTime;
  fluxCode = c.fluxCode;

  if (ownsSubScheds)
    while (nItems-->0)
      delete subSched[nItems];
  delete[] subSched;
  subSched = NULL;
  ownsSubScheds = c.ownsSubScheds;

  nItems = c.nItems;
  
  if (nItems>0)
    {  
      subSched = new calcSchedule*[nItems];
      memCheck(subSched,"calcSchedule::operator=(...): subSched");
      
      for (int itemNum=0;itemNum<nItems;itemNum++)
	subSched[itemNum] = c.subSched[itemNum];
    }

  return *this;
}  

/***************************
 ********* Preproc *********
 **************************/

/* All schedules with a single item can be collapsed.
 * The new schedule has the same properties as the sub-item
 * EXCEPT, the delay of the original schedule and a history
 * made by merging the original schedule's history with the 
 * sub-item's history.
   See point (4.) above for more details on the collapsing
   algorithm. */
void calcSchedule::collapse()
{
  int itemNum;

  verbose(3,"Examining schedule with %d items",nItems);

  while (nItems == 1)
    {
      verbose(4,"Collapsing this schedule with sub-schedule with %d items.",
	      subSched[0]->nItems);
      calcSchedule *sub = subSched[0];
      nItems = sub->nItems;
      PulseHistory *merged = new PulseHistory(sub->history,sub->delay,
					      history);
      memCheck(merged,"calcSchedule::collapse(...): history");
      /* the merged history copies what it needs, so the old one can go */
      if (ownsHistory)
	delete history;
      history = merged;
      ownsHistory = true;
      opTime = sub->opTime;
      fluxCode = sub->fluxCode;

      /* take over the sub-schedule's items, and their ownership */
      bool ownedSub = ownsSubScheds;
      calcSchedule **tmp = subSched;
      subSched = sub->subSched;
      ownsSubScheds = sub->ownsSubScheds;
      sub->subSched = NULL;
      sub->nItems = 0;
      delete[] tmp;

      /* the now-empty sub-schedule is deleted if it was ours; otherwise
	 it belongs to a Schedule object */
      if (ownedSub)
	delete sub;

    }

  for (itemNum=0;itemNum<nItems;itemNum++)
    subSched[itemNum]->collapse();

}


/***************************
 ******** Solution *********
 **************************/
/** After confirming that this schedule has not already been
    processed, the decay matrix 'D' for this schedule is set,
    PulseHistory::setDecay(...) is called on this calcSchedule's
    'history' member, and the recursion takes place. */
void calcSchedule::setDecay(Chain* chain)
{
  int itemNum;

  if (setCode != chainCode)
    {
      chain->setDecay(D,delay);
      history->setDecay(chain);

      if (nItems>0)
	for (itemNum=0;itemNum<nItems;itemNum++)
	  subSched[itemNum]->setDecay(chain);

      setCode = chainCode;
    }
  
}

/** This small code segment is separated out of setT(...) to allow
    it to be called through a topSchedule derived class object
    and still access the appropriate members. */
void calcSchedule::setSubTs(Chain* chain, calcScheduleT *schedT)
{
  int itemNum=0;

  subSched[itemNum]->setT(chain,(*schedT)[itemNum]);
  schedT->opBlock() = (*schedT)[itemNum]->total();
  for (itemNum=1;itemNum<nItems;itemNum++)
    {
      subSched[itemNum]->setT(chain,(*schedT)[itemNum]);
      schedT->opBlock() = (*schedT)[itemNum]->total() * schedT->opBlock();
    }
}

/** If compound schedule, setSubTs(...) is called to recurse and build
    master transfer matrix. If single pulse (end state of recursion),
    'Chain::fillTMat(...)' is called to fill the 'opBlockT' transfer
    matrix.  Following this, the pulsing history is applied to fill
    'calcScheduleT::histT' and then the final delay on the schedule is
    applied to fill 'calcScheduleT::totalT'. */
void calcSchedule::setT(Chain* chain, calcScheduleT *schedT)
{
  if (nItems>0)
    setSubTs(chain,schedT);
  else
    chain->fillTMat(schedT->opBlock(),opTime,fluxCode);

  schedT->hist() = history->doHistory(schedT->opBlock());

  chain->mult(schedT->total(),D,schedT->hist());


}
